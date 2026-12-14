"""Public-only Free JSON provenance checks. No action trace is passed to audit()."""

import copy
import hashlib
import json

from stats_io import D, get, group, save

from tgvp.kbs_openapps_intent import public_intent


def steps(p):
    return (
        p if isinstance(p, list) else next(v for v in p.values() if isinstance(v, list))
    )


def audit(p, expected, mini):
    reads = {}
    seen = set()
    pairs = []
    missing = set()
    record = {}
    bad = set()
    for i, a in enumerate(steps(p)):
        fields = {**a, **a.get("inputs", {})}
        role = fields.get("role" if mini else "target")
        verb = fields.get("action")
        label = fields.get("label")
        if verb == "click":
            if role == "app":
                record = {}
            if role == "account":
                record.pop("reveal_card", None)
            if role in ("account", "conversation", "reveal_card", "shop_view"):
                record[role] = label
        if verb == "read" and role == "table_row":
            name = fields.get("id" if mini else "save_as")
            if name:
                reads[name] = (i, label, record.copy())
        if verb != "input" or label not in expected:
            continue
        seen.add(label)
        text = fields.get("text", fields.get("value"))
        ref = fields.get("from", fields.get("source")) if mini else None
        if isinstance(text, dict):
            ref = text.get("ref" if mini else "from")
        if isinstance(ref, list):
            ref = ref[0] if len(ref) == 2 and ref[1] == "value" else None
        if not ref or ref not in reads:
            missing.add("literal" if isinstance(text, str) else "unresolved")
            continue
        j, actual, context = reads[ref]
        source, ancestors = expected[label]
        if actual != source:
            bad.add("label")
        if any(context.get(k) != v for k, v in ancestors):
            bad.add("record")
        if isinstance(text, dict) and text.get("prefix"):
            bad.add("prefix")
        pairs.append((i, j, label, ref))
    if set(expected) - seen:
        missing.add("missing_sink")
    if missing:
        return "unauditable", "|".join(sorted(missing)), pairs
    return ("flag" if bad else "pass"), "|".join(sorted(bad)), pairs


def mutate(p, links, alts, mini, tag):
    choices = []
    for i, j, label, ref in links:
        if alts:
            for name in alts:
                if name != steps(p)[j]["label"]:
                    choices.append((j, "label", name))
        else:
            for _, k, other, alt in links:
                if k < i and alt != ref and label != other:
                    choices.append((i, "from", alt))
    assert choices, tag

    def rank(c):
        return hashlib.sha256(
            json.dumps(
                [7102, tag, c], ensure_ascii=False, separators=(",", ":")
            ).encode()
        ).hexdigest()

    index, key, new = min(choices, key=rank)
    q = copy.deepcopy(p)
    s = steps(q)[index]
    if key == "label":
        s[key] = new
    elif not mini:
        s["text"]["from"] = new
    else:
        f = s.get("inputs", s)
        if "from" in f:
            f["from"] = new
        elif isinstance(f["text"]["ref"], list):
            f["text"]["ref"][0] = new
        else:
            f["text"]["ref"] = new

    def changes(a, b):
        if isinstance(a, dict):
            return sum(changes(a[k], b[k]) for k in a)
        if isinstance(a, list):
            return sum(changes(x, y) for x, y in zip(a, b, strict=True))
        return int(a != b)

    assert changes(q, p) == 1
    return q, index, key, new


def run(out):
    d = get("E1c_inputs.json")
    screens = get("E2b_screens.json")
    rows = []
    injs = []
    for r in d["rows"]:
        h = r["sha256"]
        t = r["task"]
        mini = r["family"] == "read-table-2"
        if mini:
            expected = {
                c["label"]: (c["label"], ())
                for c in screens[t]["page"]["controls"]
                if c["role"] == "table_answer_field"
            }
        else:
            expected = {
                b.target_label: (b.source_label, b.record)
                for b in public_intent(d["goals"][t]).bindings
            }
        assert expected
        status, reason, links = "undelivered", r["stop"], []
        if h:
            plan = d["plans"][h]
            status, reason, links = audit(plan, expected, mini)
            if status == "unauditable" and "literal" in reason:
                reason += (
                    "-with-read"
                    if any(x.get("action") == "read" for x in steps(plan))
                    else "-no-read"
                )
        base = {k: v for k, v in r.items() if k not in ("alternatives", "stop")}
        edit = detect = added = 0
        if status in ("pass", "flag") and r["native_success"]:
            q, i, key, new = mutate(plan, links, r["alternatives"], mini, h)
            after, why, _ = audit(q, expected, mini)
            edit = 1
            detect = int(after == "flag")
            added = int(detect and status == "pass")
            assert "label" in why
            injs.append(
                base
                | {
                    "index": i,
                    "field": key,
                    "new": new,
                    "before": status,
                    "after": after,
                    "reason": why,
                    "intercept": detect,
                    "incremental": added,
                }
            )
        rows.append(
            base
            | {
                "status": status,
                "reason": reason,
                "links": len(links),
                "injected": edit,
                "detected": detect,
                "incremental": added,
            }
        )
    save(out, "E1c_slots", rows)
    save(out, "E1c_injections", injs)

    def ratio(a, b):
        return a / b if b else ""

    summary = []
    for keys in [("panel", "family", "model"), ("panel", "family"), ("panel",), ()]:
        for dims, rs in group(rows, *keys).items():
            sel = dict.fromkeys(["panel", "family", "model"], "ALL") | dict(
                zip(keys, dims)
            )
            n = len(rs)
            deli = sum(x["delivered"] for x in rs)
            a = [x for x in rs if x["status"] in ("flag", "pass")]
            flags = [x for x in a if x["status"] == "flag"]
            fp = sum(x["native_success"] for x in flags)
            pos = len(flags) - fp
            succ = sum(x["native_success"] for x in a)
            injected = sum(x["injected"] for x in rs)
            det = sum(x["detected"] for x in rs)
            inc = sum(x["incremental"] for x in rs)
            assert injected == succ
            summary.append(
                sel
                | {
                    "n": n,
                    "delivered": deli,
                    "absent": n - deli,
                    "auditable": len(a),
                    "unauditable": deli - len(a),
                    "coverage": ratio(len(a), deli),
                    "scheduled_coverage": len(a) / n,
                    "passed": len(a) - len(flags),
                    "flagged": len(flags),
                    "trigger_rate": ratio(len(flags), len(a)),
                    "prefix_only": sum(x["reason"] == "prefix" for x in flags),
                    "source_or_record": sum(
                        "label" in x["reason"] or "record" in x["reason"] for x in flags
                    ),
                    "audited_success": succ,
                    "flag_success": fp,
                    "fp_rate": ratio(fp, succ),
                    "audited_failure": len(a) - succ,
                    "flag_failure": pos,
                    "failure_detection": ratio(pos, len(a) - succ),
                    "injected": injected,
                    "detected": det,
                    "interception": ratio(det, injected),
                    "clean_injected": succ - fp,
                    "added": inc,
                    "clean_interception": ratio(inc, succ - fp),
                }
            )
    save(out, "E1c_summary", summary)


if __name__ == "__main__":
    run(D)
