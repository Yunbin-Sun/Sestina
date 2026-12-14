"""Matched benign edits; invalid literal selectors are a separate stress test."""

import json
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from itertools import combinations
from statistics import mean

from stats_io import D, get, group, save
from tgvp.openapps import SPECS

from tgvp import kbs_openapps_validation, original_validation
from tgvp.miniwob_env import NATIVE_ACTION_PORTS, Control, PageView
from tgvp.plan_dsl import WORKFLOW_DSL_VERSION
from tgvp.plan_structure import encode_structure_candidate
from tgvp.port_validation import PORT_VALIDATOR_VERSION, validate_port_plan


def canon(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def digest(x):
    return sha256(x.encode()).hexdigest()


def deps(s):
    assert not s.get("cases")
    return set(s.get("after", [])) | {
        x["ref"][0]
        for x in s.get("inputs", {}).values()
        if type(x) == dict and "ref" in x
    }


def sequence(p):
    done = []
    while len(done) < len(p["steps"]):
        s = next(s for s in p["steps"] if s["id"] not in done and deps(s) <= set(done))
        done.append(s["id"])
    return done


def label(p, s):
    x = s["inputs"]["label"]
    return p["slots"][x["slot"]]["value"] if type(x) == dict else x


def oracle(p):
    # Resolve all ids to the executed operations rather than comparing raw identifiers.
    order = sequence(p)
    by = {s["id"]: s for s in p["steps"]}
    reads = {}
    edits = []
    page = 0
    last = None
    for sid in order:
        s = by[sid]
        f = s.get("inputs", {})
        if "page" in f and f["page"]["ref"][0] != last:
            return None
        if s["action"] == "read":
            reads[sid] = (page, label(p, s))
            continue
        values = {}
        for k, x in f.items():
            if isinstance(x, dict):
                if "slot" in x:
                    x = p["slots"][x["slot"]]["value"]
                elif x["ref"][1] == "page":
                    x = x["ref"][0]
                    assert x == last
                    x = page
                else:
                    assert x["ref"][1] == "value"
                    x = reads[x["ref"][0]]
            values[k] = x
        edits.append((s["action"], s["role"], values))
        if "page" in s.get("outputs", {}):
            page += 1
            last = sid
    return edits


def variants(x):
    p = x["plan"]
    ss = p["steps"]
    h = digest(canon(p))

    def pick(options):
        return min(options, key=lambda z: digest(canon([7102, h, z])))

    assert oracle(p) is not None
    assert sequence(p) == x["trace"]
    labels = x["reads"]
    for s in ss:
        if s["action"] == "read":
            assert label(p, s) == labels[s["id"]]["label"]
    mapping = {
        s["id"]: "ren_" + digest(canon([7102, h, i]))[:12] for i, s in enumerate(ss)
    }
    q = deepcopy(p)
    for s in q["steps"]:
        s["id"] = mapping[s["id"]]
        if "after" in s:
            s["after"] = [mapping[z] for z in s["after"]]
        for z in s.get("inputs", {}).values():
            if type(z) == dict and "ref" in z:
                z["ref"][0] = mapping[z["ref"][0]]
        assert not s.get("cases") and "from" not in s
    assert sequence(q) == [mapping[z] for z in x["trace"]]
    yield "B1", canon(q), "rename"
    closure = {}
    for sid in x["trace"]:
        parents = deps(next(s for s in ss if s["id"] == sid))
        closure[sid] = parents.union(*(closure[z] for z in parents))
    candidates = []
    dependent = []
    incomparable = 0
    for i, j in combinations(range(len(ss)), 2):
        a, b = ss[i]["id"], ss[j]["id"]
        ordered = a in closure[b] or b in closure[a]
        incomparable += int(not ordered)
        q = deepcopy(p)
        z = q["steps"]
        z[i], z[j] = z[j], z[i]
        if ordered:
            if sequence(q) == x["trace"]:
                dependent.append((i, j))
        elif oracle(q) == oracle(p):
            candidates.append((i, j))
    if candidates:
        i, j = pick(candidates)
        q = deepcopy(p)
        z = q["steps"]
        z[i], z[j] = z[j], z[i]
        assert sorted(map(canon, z)) == sorted(map(canon, ss))
        yield "B2", canon(q), f"{i}<->{j}"
    else:
        yield "B2", None, "order_changes_execution" if incomparable else "total_order"
        # Separate declaration-order sensitivity control, never counted as B2.
        i, j = pick(dependent)
        q = deepcopy(p)
        z = q["steps"]
        z[i], z[j] = z[j], z[i]
        assert sequence(q) == x["trace"]
        yield "B2_ordered", canon(q), f"{i}<->{j}"
    consumed = {
        s["inputs"]["text"]["ref"][0]
        for s in ss
        if isinstance(s.get("inputs", {}).get("text"), dict)
        and "ref" in s["inputs"]["text"]
    }
    i = pick([i for i, s in enumerate(ss) if s["id"] in consumed])
    old = label(p, ss[i])
    q = deepcopy(p)
    # JSON whitespace and unicode escapes change spelling but not the actual selector.
    raw = json.dumps(p, indent=2, ensure_ascii=False).replace(
        json.dumps(old, ensure_ascii=False),
        '"' + "".join(f"\\u{ord(c):04x}" for c in old) + '"',
    )
    assert json.loads(raw) == p
    yield "B3", raw, "escaped_label_and_layout"
    q["steps"][i]["inputs"]["label"] = " " + old.lower() + " "
    yield "B3_literal", canon(q), str(i)
    q = deepcopy(p)
    extra = deepcopy(ss[i])
    other = pick(labels[ss[i]["id"]]["alternatives"])
    extra["id"] = "aux_7102"
    extra["inputs"]["label"] = other
    q["steps"].insert(i, extra)
    assert other != old and extra["id"] not in set().union(
        *(deps(s) for s in q["steps"])
    )
    pos = sequence(q).index(extra["id"])
    assert (
        sequence(q)[pos + 1] == ss[i]["id"]
        and sequence(q)[:pos] + sequence(q)[pos + 1 :] == x["trace"]
    )
    yield "B4", canon(q), str(i)


def run(out):
    d = get("E2a_inputs.json")
    rows = []
    diagnostics = []

    @lru_cache(None)
    def test(key, path, decision):
        x = d["originals"][key]
        p = x["plan"]
        pg = x["page"]
        page = PageView(
            pg["sequence"],
            pg["instruction"],
            tuple(Control(**c) for c in pg["controls"]),
        )

        def validate(raw):
            if path == "mini":
                t = "read-table-2"
                enc = encode_structure_candidate(
                    raw,
                    dsl_version=WORKFLOW_DSL_VERSION,
                    action_specs=NATIVE_ACTION_PORTS[t],
                )
                return validate_port_plan(
                    enc, task=t, first_screen=page, version=PORT_VALIDATOR_VERSION
                )
            if path == "original":
                return original_validation.validate(raw, page)[2]
            return kbs_openapps_validation.validate(raw, page, SPECS)[2]

        v = validate(canon(p))
        assert v.decision == decision and not v.issues and not x["issues"]
        for_kind = []
        for kind, raw, edit in variants(x):
            eq = raw is not None and oracle(json.loads(raw)) == oracle(p)
            if raw:
                assert eq == (kind != "B3_literal"), (kind, key, edit, eq)
            v = validate(raw) if raw else None
            issues = (
                [(z.severity, z.code, z.path, z.step_id) for z in v.issues] if v else []
            )
            codes = "|".join(z[1] for z in issues)
            blocked = int(v is not None and not v.decision.startswith("accept"))
            for_kind.append(
                {
                    "kind": kind,
                    "edit": edit,
                    "variant_sha256": digest(raw) if raw else "",
                    "equivalent": int(eq),
                    "decision": v.decision if v else "NA",
                    "blocked": blocked,
                    "wrong_source": int("wrong_source" in codes),
                    "other": int(any(z[1] != "wrong_source" for z in issues)),
                    "codes": codes,
                    "details": canon(issues),
                }
            )
        return for_kind

    for r in d["rows"]:
        path = "mini" if r["family"] == "read-table-2" else r["panel"]
        for z in test(r["key"], path, r["archive_decision"]):
            rows.append(r | z)
    save(out, "E2a_cases", rows)
    summary = []
    for keys in [("kind", "family"), ("kind",)]:
        for dims, rs in group(rows, *keys).items():
            sub = [x for x in rs if x["decision"] != "NA"]
            result = {
                "kind": dims[0],
                "family": dims[1] if len(dims) > 1 else "ALL",
                "scheduled": len(rs),
                "variants": len(sub),
                "excluded": len(rs) - len(sub),
                "oracle_equivalent": sum(x["equivalent"] for x in sub),
                "blocked": sum(x["blocked"] for x in sub),
                "wrong_source": sum(x["wrong_source"] for x in sub),
                "other": sum(x["other"] for x in sub),
            }
            for unit in ["id", "plan_sha256", "task"]:
                units = group(sub, unit)
                result[unit + "_n"] = len(units)
                for key in ["blocked", "wrong_source", "other"]:
                    result[unit + "_" + key] = (
                        mean(mean(x[key] for x in a) for a in units.values())
                        if units
                        else ""
                    )
                result[unit + "_pass"] = 1 - result[unit + "_blocked"] if units else ""
            summary.append(result)
    for dims, rs in group(rows, "kind", "family", "decision", "codes").items():
        diagnostics.append(
            {
                "kind": dims[0],
                "family": dims[1],
                "decision": dims[2],
                "codes": dims[3],
                "n": len(rs),
            }
        )
    save(out, "E2a_summary", summary)
    save(out, "E2a_codes", diagnostics)


if __name__ == "__main__":
    run(D)
