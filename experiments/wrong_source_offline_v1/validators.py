"""Production functions or verbatim definitions extracted without browser dependencies."""

import ast
import inspect
import re
import sys
import types
from dataclasses import asdict

from archive_input import ROOT, TABLE, canon, digest, load, read

sys.path.insert(0, str(ROOT / "src"))
from tgvp import kbs_openapps_validation as oa
from tgvp import plan_dsl as dsl
from tgvp import plan_structure as st
from tgvp import plan_validation as val
from tgvp import port_validation as pv
from tgvp.miniwob_env import NATIVE_ACTION_PORTS, Control, PageView, catalog_screen
from tgvp.native_task_catalog import screen_sha256

LEGACY = ROOT / "paper_polished/新工作流筛选"
PROTOCOL = ROOT / "runs/openapps_transfer_panel_20261202/frozen-protocol.json"
PASS = {"accept", "accept_with_warning"}


def definitions(file, names, ns, pins):
    """Compile only named, unchanged functions/constants. No top-level side effects."""
    path = LEGACY / file
    tree = ast.parse(read(path, pins[file]), str(path))
    keep = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            keep.append(node)
        if isinstance(node, ast.Assign) and any(
            isinstance(z, ast.Name) and z.id in names for z in ast.walk(node.targets[0])
        ):
            keep.append(node)
    exec(compile(ast.Module(keep, []), str(path), "exec"), ns)  # noqa: S102 - pinned legacy definitions only
    assert set(names) <= ns.keys()


def suppress(fn, scope, mini=False):
    """Replace exactly one standalone diagnostic call by pass, prior to decision logic."""
    source = inspect.getsource(fn)
    tree = ast.parse(source)
    targets = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Expr) or not isinstance(node.value, ast.Call):
            continue
        call = node.value
        if not mini:
            if not isinstance(call.func, ast.Attribute) or call.func.attr != "append":
                continue
            call = call.args[0]
        if (
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == ("report" if mini else "ValidationIssue")
            and getattr(call.args[0], "value", None) == "wrong_source"
        ):
            targets.append(node)
    (target,) = targets

    class OnlyOne(ast.NodeTransformer):
        def visit_Expr(self, node):
            return ast.copy_location(ast.Pass(), node) if node is target else node

    namespace = scope.copy()
    exec(compile(OnlyOne().visit(tree), "<suppressed-" + fn.__name__ + ">", "exec"), namespace)  # noqa: S102 - isolated validator function only
    return namespace[fn.__name__], {
        "function": fn.__name__,
        "source_sha256": digest(source),
        "removed": ast.unparse(target),
        "line": inspect.getsourcelines(fn)[1] + target.lineno - 1,
    }


def setup():
    pins = load(PROTOCOL, "60c0e51ddb150557addf2a53aac552a0450164a36560b6381fc4c99ac33edb63")["code_sha256"]
    ns = dict(
        vars(dsl),
        re=re,
        EncodedStructure=st.EncodedStructure,
        encode_structure=st.encode_structure,
        validate_port_plan=pv.validate_port_plan,
        PORT_VALIDATOR_VERSION=pv.PORT_VALIDATOR_VERSION,
        ValidationIssue=val.ValidationIssue,
        ValidationResult=val.ValidationResult,
    )
    definitions("openapps_session.py", ["PAGE", "LABEL", "SPECS"], ns, pins)
    conversation = ns["SPECS"]["click", "conversation"]
    definitions("openapps_planning.py", ["validate_ports"], ns, pins)
    definitions(
        "openapps_transfer.py",
        ["SPECS", "CARD_FIELDS", "DRAFT", "TOTAL_PREFIX", "ORDERS", "REVEAL", "public_slots", "validate"],
        ns,
        pins,
    )
    # public_intent imports just this public vocabulary/parser for the two legacy workflows.
    module = types.ModuleType("openapps_transfer")
    module.__dict__.update(ns)
    assert "openapps_transfer" not in sys.modules
    sys.modules["openapps_transfer"] = module
    specs = ns["SPECS"] | {("click", "conversation"): conversation}
    mini_off, m = suppress(pv.validate_port_plan, vars(pv), True)
    old_off, o = suppress(ns["validate"], ns)
    check, e = suppress(oa.source_issues, vars(oa))
    ext_off = types.FunctionType(oa.validate.__code__, dict(vars(oa), source_issues=check))
    ext_off.__kwdefaults__ = oa.validate.__kwdefaults__
    arms = {
        "mini": (pv.validate_port_plan, mini_off),
        "original": (ns["validate"], old_off),
        "extension": (oa.validate, ext_off),
    }
    return (arms, specs), {"mini": m, "original": o, "extension": e}


def page(data):
    return PageView(
        data["sequence"],
        data["instruction"],
        tuple(Control(**{k: c[k] for k in ("ref", "role", "label", "value")}) for c in data["controls"]),
    )


def paired(engine, r, raw):
    arms, specs = engine
    pg = page(r["page"])
    assert pg.sequence == 0
    version = r["v"].get("validator_version", pv.PORT_VALIDATOR_VERSION)
    assert version == pv.PORT_VALIDATOR_VERSION
    key = "mini" if r["family"] == TABLE else r["panel"]
    if key == "mini" and r["screen_hash"]:
        assert screen_sha256(catalog_screen(TABLE, pg)) == r["screen_hash"]
    results = []
    for fn in arms[key]:
        if key == "mini":
            enc = st.encode_structure_candidate(
                raw, dsl_version=dsl.WORKFLOW_DSL_VERSION, action_specs=NATIVE_ACTION_PORTS[TABLE]
            )
            verdict = fn(enc, task=TABLE, first_screen=pg, version=version)
        elif key == "original":
            _, enc, verdict = fn(raw, pg)
        else:
            _, enc, verdict = fn(raw, pg, specs)
        results.append({"decision": verdict.decision, "issues": [asdict(x) for x in verdict.issues]})
    full, off = results
    retained = [i for i in full["issues"] if i["code"] != "wrong_source"]
    match = canon(retained) == canon(off["issues"])
    return full, off, int(match)


def replay(engine, r):
    full, off, match = paired(engine, r, r["raw"])
    logged = {k: r["v"][k] for k in ("decision", "issues")}
    return {
        "original_full": full,
        "original_off": off,
        "original_match": int(canon(full) == canon(logged)),
        "original_non_target_match": match,
        "original_off_match": int(canon(off) == canon(logged)),
    }


def compare(engine, r, raw, sink, index):
    full, off, match = paired(engine, r, raw)
    path = f"/steps/{index}/inputs/text" + ("" if r["panel"] == "original" else "/ref/0")
    found = any(
        i["code"] == "wrong_source"
        and i["severity"] == "error"
        and i["step_id"] == sink
        and i["path"] == path
        for i in full["issues"]
    )
    reject = full["decision"] not in PASS
    off_reject = off["decision"] not in PASS
    detected = reject and found
    return {
        "variant_full": full,
        "variant_off": off,
        "expected_path": path,
        "non_target_match": match,
        "full_block": int(reject),
        "off_block": int(off_reject),
        "detected": int(detected),
        "independent": int(detected and not off_reject and match),
    }
