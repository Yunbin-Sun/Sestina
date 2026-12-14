"""Frozen graph projection, for complete deliveries only."""

import json, math
from math import log2
from collections import Counter
from dataclasses import replace
from . import plan_dsl, openapps
from .strict import review_encoding
from .miniwob_env import NATIVE_ACTION_PORTS
from .plan_dsl import Operation, SlotRef, WORKFLOW_DSL_VERSION
from .plan_adaptation import interpret_plan, PlanInterpretation
from .plan_structure import (
    ControlDependency,
    _signature,
    encode_structure,
    encode_structure_candidate,
)


def projected_class(graph):
    """Inline SlotRef as a constant and remove eligible same-kind ordering constraints."""

    def constant(expr, *, guard=False):
        if isinstance(expr, SlotRef) and expr.name in graph.slots:
            value = graph.slots[expr.name].value
            # A constant marker leaves the PSE value-agnostic even for list-valued slots.
            if guard:
                return value if type(value) is bool else "constant"
            return value if type(value) in (str, int, bool) else "constant"
        if isinstance(expr, Operation):
            return replace(expr, args=tuple(constant(arg) for arg in expr.args))
        return expr

    def reach(edges):
        descendants = {n.id: set() for n in graph.nodes}
        for source, target in edges:
            descendants[source].add(target)
        for middle in descendants:
            for targets in descendants.values():
                if middle in targets:
                    targets.update(descendants[middle])
        return {
            (source, target)
            for source, targets in descendants.items()
            for target in targets
        }

    types = {n.id: (n.action, n.role) for n in graph.nodes}
    after = [c for c in graph.controls if c.kind == "after"]
    branches = [
        replace(c, when=constant(c.when, guard=True))
        for c in graph.controls
        if c.kind == "branch"
    ]
    guarded = {step for c in branches for step in (c.source, c.target)}
    # Mixed control/data paths can also impose a cross-step producer dependency.
    data_links = {(b.source, b.target) for b in graph.bindings}
    order = {(c.source, c.target) for c in after}
    # Preserve order around any branch/loop. For unconditional plans close the order
    # before dropping eligible same-kind edges so chains retain barriers to other actions.
    if not branches:
        closure = reach(order)
    else:
        closure = order
    dependency_paths = (
        {
            (u, v)
            for a, b in data_links
            for u in types
            if u == a or (u, a) in reach_all
            for v in types
            if v == b or (b, v) in reach_all
        }
        if (reach_all := reach(order | data_links))
        else set()
    )
    kept = {
        (a, b)
        for a, b in closure
        if a != b
        and (
            types[a] != types[b]
            or (a, b) in dependency_paths
            or (b, a) in dependency_paths
            or a in guarded
            or b in guarded
        )
    }
    controls = tuple(
        ControlDependency(a, b, "after", ()) for a, b in sorted(kept)
    ) + tuple(branches)
    nodes = tuple(
        replace(
            n,
            inputs=tuple(
                replace(p, expression=constant(p.expression)) for p in n.inputs
            ),
            outputs=tuple(
                replace(p, expression=constant(p.expression)) for p in n.outputs
            ),
        )
        for n in graph.nodes
    )
    remaining_slots = tuple(b for b in graph.slot_bindings if b.name not in graph.slots)
    projected = replace(
        graph, nodes=nodes, controls=controls, slot_bindings=remaining_slots, slots={}
    )
    return _signature(projected, with_values=False)


def mini_projection(event, task, page, old_graph, old, new, edits):
    if new == old or not edits:
        assert old_graph and old
        from tgvp.plan_structure import _build_graph

        # Old graph can come from the offline relaxed recovery of explicit output declarations.
        p = interpret_plan(
            event["raw"],
            format=event["draft_format"],
            task=task,
            first_page=page,
            dsl_version=WORKFLOW_DSL_VERSION,
            allow_output_declarations=True,
        )
        graph = _build_graph(p.candidate, NATIVE_ACTION_PORTS[task], p.evidence)
        assert _signature(graph, with_values=False) == old
        return projected_class(graph)
    doc = json.loads(event["raw"])
    for path, reason in edits.items():
        if reason not in ("explicit_checkbox_label", "unique_search_page_source"):
            continue
        node = doc
        *parents, key = path[1:].split("/")
        for part in parents:
            node = node[
                int(part)
                if isinstance(node, list)
                else part.replace("~1", "/").replace("~0", "~")
            ]
        value = node.pop(key)
        if reason == "explicit_checkbox_label":
            node["label"] = value
    raw = json.dumps(doc, ensure_ascii=False)
    p = interpret_plan(
        raw,
        format=event["draft_format"],
        task=task,
        first_page=page,
        dsl_version=WORKFLOW_DSL_VERSION,
        allow_output_declarations=True,
    )
    encoded = encode_structure(
        p.candidate,
        raw=raw,
        action_specs=NATIVE_ACTION_PORTS[task],
        evidence=p.evidence,
    )
    assert encoded.structure_class == new
    return projected_class(encoded.graph)


def scheduled_entropy(classes, k):
    n = classes.total()
    return -sum(count / k * log2(count / k) for count in classes.values()) + (
        k - n
    ) / k * log2(k)


def entropy(classes):
    counts = Counter(classes)
    total = counts.total()
    if total < 2:
        return None
    return sum(-(n / total) * math.log2(n / total) for n in counts.values())


def project_mini(task, page, style, raw):
    options = {
        "format": style,
        "task": task,
        "first_page": page,
        "dsl_version": WORKFLOW_DSL_VERSION,
    }
    if style == "dsl":
        try:
            candidate = plan_dsl.parse_mini_archive(raw, WORKFLOW_DSL_VERSION)
        except plan_dsl.CandidateError:
            return None, None
        parsed = PlanInterpretation(raw, style, task, candidate)
    else:
        parsed = interpret_plan(raw, **options)
    if (
        style == "free_json"
        and parsed.issue
        and parsed.issue.code == "unsupported_field"
        and parsed.issue.message == "Cannot interpret 'outputs'"
    ):
        parsed = interpret_plan(raw, **options, allow_output_declarations=True)
    encoded = (
        encode_structure(
            parsed.candidate,
            raw=raw,
            action_specs=NATIVE_ACTION_PORTS[task],
            evidence=parsed.evidence,
        )
        if parsed.candidate
        else None
    )
    cls = encoded.structure_class if encoded else None
    issue = encoded.issue if encoded else parsed.issue
    old = {
        "status": "encoded" if cls else "uncodable",
        "reason": issue.code if issue else None,
        "structure_class": cls,
        "value_structure_class": encoded.value_structure_class if encoded else None,
    }
    strict, edits = review_encoding(raw, style, task, page, old)
    projected = projected_class(encoded.graph) if cls else None
    strict_cls = strict["structure_class"]
    if strict_cls is None or strict_cls == cls:
        return projected, projected if strict_cls else None
    return projected, mini_projection(
        {"raw": raw, "draft_format": style},
        task,
        page,
        encoded.graph if encoded else None,
        cls,
        strict_cls,
        edits,
    )


def project_openapps(raw, style):
    specs, compile_free, strict_free = (
        openapps.SPECS,
        openapps.compile_free,
        openapps.strict_free,
    )
    strict_ok = True
    adapted = raw
    if style == "free_json":
        parse_errors = (
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            AttributeError,
            RecursionError,
        )
        try:
            document = compile_free(raw, specs=specs)
        except parse_errors:
            return None, None
        try:
            strict_document = strict_free(raw)
        except parse_errors:
            strict_ok = False
        else:
            assert strict_document == document
        adapted = json.dumps(document, ensure_ascii=False)
    encoded = encode_structure_candidate(
        adapted, dsl_version=WORKFLOW_DSL_VERSION, action_specs=specs
    )
    projected = projected_class(encoded.graph) if encoded.graph else None
    return projected, projected if strict_ok else None
