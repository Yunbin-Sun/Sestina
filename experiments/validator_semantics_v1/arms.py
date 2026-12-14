"""Frozen baseline + two source policies. No labels from the oracle or stored verdicts."""

import ast, inspect, json, sys
from collections import defaultdict
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

K = Path(__file__).resolve().parents[2] / "paper_polished/sestina/analysis/kbs_rev2"
sys.path.insert(0, str(K / "runtime"))
from tgvp import (
    kbs_openapps_validation as ext,
    original_validation as old,
    port_validation as pv,
)
from tgvp.openapps import SPECS, ORIGINAL_SPECS, compile_free
from tgvp.kbs_openapps_intent import public_intent, SourceBinding, TransferIntent
from tgvp.plan_dsl import Operation, SlotRef, OutputRef, WORKFLOW_DSL_VERSION
from tgvp.plan_structure import encode_structure_candidate
from tgvp.miniwob_env import PageView, Control, NATIVE_ACTION_PORTS, TABLE_TASK


def mini_gate():
    # Only the per-binding MiniWoB source loop is removed in this private copy.
    tree = ast.parse(inspect.getsource(pv.validate_port_plan))
    (loop,) = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.For)
        and "bindings[step_id, ExpressionSite" in ast.unparse(n.iter)
    ]
    assert [
        c.args[0].value
        for c in ast.walk(loop)
        if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "report"
    ] == ["wrong_source"]
    loop.iter = ast.copy_location(ast.Tuple(elts=[], ctx=ast.Load()), loop.iter)
    scope = vars(pv).copy()
    exec(compile(tree, "<private-shared-gate>", "exec"), scope)
    return scope["validate_port_plan"]


GATE = mini_gate()


def marker(fn, fragment):
    lines, start = inspect.getsourcelines(fn)
    (idx,) = [i for i, s in enumerate(lines) if fragment in s]
    return fn.__code__, start + idx


# Observe real execution, including missing sinks and transformed or literal expressions.
MARKS = {
    marker(pv.validate_port_plan, 'target_role = "table_answer_field"'): "enter",
    marker(pv.validate_port_plan, "for edge in bindings[step_id,"): "step_id",
    marker(pv.validate_port_plan, "source_label = inputs.get(edge.source"): "edge",
    marker(ext.source_issues, "selectors = dict"): "enter",
    marker(ext.source_issues, "position = identity_ref(node"): "node",
    marker(ext.source_issues, "read = steps[edge.source]"): "binding",
    marker(old.validate, "sources = ("): "enter",
    marker(old.validate, "read = upstream(step.inputs"): "step",
    marker(old.validate, "parent = read and"): "parent",
}
CODES = {f for f, n in MARKS}


def observe(fn):
    log = set()

    def trace(frame, event, arg):
        if frame.f_code not in CODES:
            return None
        key = MARKS.get((frame.f_code, frame.f_lineno))
        if event == "line" and key:
            loc = frame.f_locals
            if key == "enter":
                log.add(("enter", None))
            elif key == "edge":
                log.add(("reference", loc["step_id"]))
            elif key == "binding":
                if loc["edge"]:
                    log.add(("reference", loc["node"].id))
            elif key == "parent":
                if loc["read"]:
                    log.add(("reference", loc["step"].id))
            else:
                log.add(("sink", loc[key] if key == "step_id" else loc[key].id))
        return trace

    previous = sys.gettrace()
    try:
        sys.settrace(trace)
        result = fn()
    finally:
        sys.settrace(previous)
    return result, log


def literal(expr, graph):
    if isinstance(expr, SlotRef):
        slot = graph.slots.get(expr.name)
        return slot.value if slot else None
    if isinstance(expr, Operation) and expr.op == "concat":
        args = [literal(v, graph) for v in expr.args]
        if all(isinstance(v, str) for v in args):
            return "".join(args)
    return expr if isinstance(expr, str) else None


def leaves(expr, g, pos=()):
    if isinstance(expr, OutputRef):
        return [pos], False, False
    if isinstance(expr, Operation) and expr.op == "concat":
        refs = []
        changed = unknown = False
        for i, arg in enumerate(expr.args):
            paths, edit, bad = leaves(arg, g, pos + (i,))
            refs.extend(paths)
            changed |= edit
            unknown |= bad
        return refs, changed, unknown
    v = literal(expr, g)
    return [], bool(v), v is None


def analyze(g, intent, mini, screen):
    nodes = {s.id: s for s in g.nodes}
    inputs = {
        s.id: {p.name: p.expression for p in s.inputs if p.present} for s in g.nodes
    }
    labels = {k: literal(v.get("label"), g) for k, v in inputs.items()}
    ups = defaultdict(list)
    for e in g.bindings:
        if e.site.kind == "input":
            ups[e.target, e.site.port, e.site.arguments].append(e)

    def record(s, need, seen):
        if not need:
            return "ok"
        if s.id in seen:
            return "unknown"
        links = ups[s.id, "page", ()]
        if len(links) != 1 or links[0].output_path != ("page",):
            return "unknown"
        prev = nodes.get(links[0].source)
        if not prev or prev.role == "app":
            return "unknown"
        role, want = need[0]
        if prev.role == role and prev.action == "click":
            actual = labels[prev.id]
            if not actual:
                return "unknown"
            if actual != want:
                return "unknown" if role == "reveal_card" else "wrong"
            return record(prev, need[1:], seen | {s.id})
        if prev.role in {
            "account",
            "shop_view",
            "conversation",
            "checkout",
            "reveal_card",
        }:
            return "unknown"
        return record(prev, need, seen | {s.id})

    task = []
    checks = {}
    seen = set()
    needs = {b.target_label: b for b in intent.bindings}
    selectors = dict(intent.selectors)
    visible = {c.label for c in screen.controls if c.role == "table_row"}
    for i, s in enumerate(g.nodes):
        lab = labels[s.id]
        path = f"/steps/{i}/inputs"
        if s.role in selectors and lab != selectors[s.role]:
            task.append(
                dict(
                    code="task_mismatch",
                    path=path + "/label",
                    step_id=s.id,
                    severity="error",
                    evidence={"expected_label": selectors[s.role]},
                )
            )
        if (
            s.action != "input"
            or s.role != ("table_answer_field" if mini else "field")
            or lab not in needs
        ):
            continue
        b = needs[lab]
        seen.add(lab)
        refs, edit, bad = leaves(inputs[s.id].get(b.target_port), g)
        edges = [e for p in refs for e in ups[s.id, b.target_port, p]]
        status = "unknown"
        source = None
        if not bad and len(refs) == len(edges) == 1:
            e = edges[0]
            r = nodes.get(e.source)
            source = e.source
            actual = labels.get(source)
            if (
                r
                and (r.action, r.role) == ("read", "table_row")
                and e.output_path == (b.source_port,)
                and actual
                and (not mini or actual in visible)
            ):
                context = record(r, b.record, set())
                if context != "unknown":
                    status = (
                        "wrong"
                        if context == "wrong" or actual != b.source_label
                        else "ok"
                    )
        checks[i] = dict(
            source=source,
            status=status,
            transform=bool(refs and edit),
            reference=bool(edges),
        )
    if not mini and (missing := sorted(needs.keys() - seen)):
        task.append(
            dict(
                code="task_mismatch",
                path="/steps",
                step_id=None,
                severity="error",
                evidence={"missing_fields": missing},
            )
        )
    return task, checks


def policy(version, gate, other, checks, mini):
    errors = any(z["severity"] == "error" for z in other)
    codes = defaultdict(list)
    for i, c in checks.items():
        if c["status"] == "wrong":
            codes["wrong_source"].append(i)
        if version == 2:
            if c["status"] == "unknown":
                codes["untraceable_source"].append(i)
            if c["transform"]:
                codes["value_transformation"].append(i)
    if errors or codes.get("wrong_source") or (codes and not mini):
        return "revise", dict(codes)
    return gate, dict(codes)


def page(data):
    return PageView(
        0,
        data["instruction"],
        tuple(
            Control(**{k: c[k] for k in ("ref", "role", "label", "value")})
            for c in data["controls"]
        ),
    )


@lru_cache(maxsize=4096)
def run(raw, pg, route, mode="full"):
    view = page(json.loads(pg))
    mini = route == "mini"
    specs = (
        NATIVE_ACTION_PORTS[TABLE_TASK]
        if mini
        else ORIGINAL_SPECS
        if route in ("original", "free")
        else SPECS
    )
    if route.startswith("free"):
        try:
            raw = json.dumps(compile_free(raw, specs=specs), ensure_ascii=False)
        except (
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            AttributeError,
            RecursionError,
        ) as exc:
            return dict(
                stage="adaptation_failed",
                reason=type(exc).__name__,
                v0="NA",
                v1="NA",
                v2="NA",
            )
    declared = None
    if mode == "task_sentence":
        (sentence,) = [
            s
            for s in view.instruction.splitlines()
            if not s.startswith("The earlier request about the ")
        ]
        declared = public_intent(sentence)
        assert declared
    enc = encode_structure_candidate(
        raw, dsl_version=WORKFLOW_DSL_VERSION, action_specs=specs
    )
    kwargs = dict(
        task=TABLE_TASK if mini else "openapps",
        first_screen=view,
        version=pv.PORT_VALIDATOR_VERSION,
        action_specs=specs,
    )
    if mini:
        baseline, log = observe(lambda: pv.validate_port_plan(enc, **kwargs))
        gate = GATE(enc, **kwargs)
    elif route == "original":
        (_, _, baseline), log = observe(lambda: old.validate(raw, view))
        gate = old.validate_ports(raw, view, specs)[2]
    else:
        (_, _, baseline), log = observe(
            lambda: ext.validate(raw, view, specs, source_intent=declared)
        )
        gate = pv.validate_port_plan(enc, **kwargs)
    issues = [asdict(x) for x in baseline.issues]
    common = [asdict(x) for x in gate.issues]
    expected = [x for x in issues if x["code"] != "wrong_source"]
    entered = ("enter", None) in log
    intent = None
    checks = {}
    if mini and enc.graph:
        bindings = tuple(
            SourceBinding(c.label, c.label, ())
            for c in view.controls
            if c.role == "table_answer_field"
        )
        intent = TransferIntent(bindings)
    elif not mini and gate.decision.startswith("accept"):
        intent = declared or public_intent(view.instruction)
        if intent is None and route != "original":
            common.append(
                dict(
                    code="unrecognized_instruction",
                    severity="error",
                    path="/steps",
                    step_id=None,
                    evidence={
                        "detail": "No public source declaration for this instruction"
                    },
                )
            )
    assert entered == (intent is not None)
    ids = {s.id: i for i, s in enumerate(enc.graph.nodes)} if enc.graph else {}
    if intent:
        extra, checks = analyze(enc.graph, intent, mini, view)
        common.extend(extra)
    assert common == expected, (route, common, expected)
    sinks = sorted(ids[x] for k, x in log if k == "sink")
    assert sinks == sorted(checks), (sinks, checks)
    refs = sorted(ids[x] for k, x in log if k == "reference")
    stage = (
        ("target" if sinks else "no_target")
        if entered
        else (
            "no_intent"
            if any(x["code"] == "unrecognized_instruction" for x in common)
            else "early_block"
        )
    )
    v0codes = sorted(
        {int(z["path"].split("/")[2]) for z in issues if z["code"] == "wrong_source"}
    )
    result = dict(
        stage=stage,
        reason="",
        sinks=sinks,
        refs0=refs,
        refs12=[i for i, c in checks.items() if c["reference"]],
        checks=checks,
        common=[(x["code"], x["path"]) for x in common],
        v0=baseline.decision,
        codes0={"wrong_source": v0codes} if v0codes else {},
        issues=issues,
    )
    for j in [1, 2]:
        if entered:
            decision, diag = policy(j, gate.decision, common, checks, mini)
        else:
            decision = "revise" if len(common) > len(gate.issues) else gate.decision
            diag = {}
        result[f"v{j}"] = decision
        result[f"codes{j}"] = diag
    return result
