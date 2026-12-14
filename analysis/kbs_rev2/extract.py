"""Export minimum inputs from scheduled journals. No SQLite access."""

import csv
import io
import zipfile

from local import *


def slots():
    return csv.DictReader(open(A / "kbs_rev1/inputs/slots.csv"))


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def actions(es):
    return [
        e["action"] if isinstance(e["action"], dict) else e
        for e in es
        if e["kind"] in ("action", "plan_action")
    ]


def alternatives(a):
    return sorted(
        c["label"]
        for c in a["before"]["controls"]
        if c["role"] == "table_row"
        and isinstance(c["value"], str)
        and c["label"] != a["inputs"]["label"]
        and c["value"] != a["outputs"]["value"]
    )


def ws():
    z = zipfile.ZipFile("experiments/wrong_source_offline_v1.zip")

    def read(n):
        return z.read("wrong_source_offline_v1/" + n)

    for l in read("SHA256SUMS").decode().splitlines():
        h, f = l.split()
        assert hashlib.sha256(read(f)).hexdigest() == h
    orig = {}
    rows = []
    for s in csv.DictReader(io.StringIO(read("samples.csv").decode())):
        f = Path(s["source"])
        es = (
            list(map(json.loads, f.read_bytes().splitlines()))
            if f.is_file()
            else [
                get(p)
                for p in sorted(f.glob("*.json"))
                if p.stem.split("-")[-1]
                in ("candidate", "validation", "action", "plan_action")
            ]
        )
        raw = next(e["raw"] for e in es if e["kind"] in ("candidate", "first_draft"))
        p = json.loads(raw)
        h = sha(canonical(p))
        assert sha(raw) == s["raw_sha256"] and h == s["plan_sha256"]
        acts = actions(es)
        page = acts[0]["before"]
        reads = {
            a["step_id"]: {
                "label": a["inputs"]["label"],
                "alternatives": alternatives(a),
            }
            for a in acts
            if a["action"] == "read"
        }
        x = {
            "plan": p,
            "page": page,
            "reads": reads,
            "trace": [a["step_id"] for a in acts],
            "issues": next(e["issues"] for e in es if e["kind"] == "validation"),
        }
        key = sha(canonical(x))
        orig[key] = x
        rows.append(
            dict(
                key=key,
                **{
                    k: s[k]
                    for k in [
                        "id",
                        "task",
                        "family",
                        "panel",
                        "plan_sha256",
                        "archive_decision",
                        "raw_sha256",
                    ]
                },
            )
        )
    assert len(rows) == 2402 and len({s["plan_sha256"] for s in rows}) == 450
    put(D / "E2a_inputs.json", {"rows": rows, "originals": orig})


def free():
    main = {
        (x["instance_id"], x["repeat"]): x
        for x in get(
            "runs/formal_four_experiment_statistics.rLRki1/main_positions.json"
        )
        if x["method"] == "free_json"
        and x["temperature"] == 0.7
        and x["task"] == "read-table-2"
    }
    rows = []
    plans = {}
    goals = {}
    for x in slots():
        pn, t, m, j = x["panel"], x["task"], x["model"], int(x["repeat"])
        oa = pn in ("original", "all36")
        if x["arm"] != "free_json" or not (
            oa or pn in ("main", "all40") and t.startswith("read-table-2")
        ):
            continue
        family = (
            "message-transfer"
            if t.startswith("e1-")
            else t.split("-")[0]
            if oa
            else "read-table-2"
        )
        if pn == "main":
            r = main[t, j]
            raw = get(r["delivery"]["draft_event"])["raw"] if r["delivery"] else ""
            success = r["success"]
            stop = r["reason"]
            acts = []
        elif pn == "original":
            f = (
                Path("runs/openapps_transfer_formal_main_20261202/events")
                / f"{t}--r{j:02}--D"
            )
            es = [
                get(p)
                for p in sorted(f.glob("*.json"))
                if p.stem.split("-")[-1] in ("delivery", "plan_action", "outcome")
            ]
            raw = next((e["raw"] for e in es if e["kind"] == "delivery"), "")
            success = es[-1]["native_success_within_limit"]
            stop = es[-1]["stop"]
            acts = actions(es)
        else:
            f = (
                batch(m.replace("P3bc", "P3b"), oa, t)
                / f"{t}__free_json__{j if oa else j - 1:04}"
            )
            result = get(f / "result.json")
            es = list(
                map(
                    json.loads,
                    (f / f"attempt-{result['attempt']:04}.jsonl")
                    .read_bytes()
                    .splitlines(),
                )
            )
            raw = next((e["raw"] for e in es if e["kind"] == "delivered_plan"), "")
            success = result["native_success"]
            stop = result["stop_reason"]
            acts = actions(es)
        assert int(bool(success)) == int(x["success"]) and bool(raw) == bool(
            int(x["delivered"])
        ), (pn, t, m, j, success, x["success"], bool(raw), x["delivered"])
        if oa and acts:
            g = acts[0]["before"]["instruction"]
            if family == "purchase":
                g = g.split("Ship it to")[0] + "Ship it to 'recipient' at 'address'."
            assert goals.setdefault(t, g) == g
        h = sha(raw) if raw else ""
        if raw:
            p = json.loads(raw)
            if family == "purchase":
                for s in p if isinstance(p, list) else p["steps"]:
                    if s.get("action") == "input" and isinstance(s.get("text"), str):
                        s["text"] = "[literal]"
            plans[h] = p
        alt = []
        if oa and success and family == "purchase":
            reads = [a for a in acts if a["action"] == "read"]
            assert len({a["outputs"]["value"] for a in reads}) == len(reads) == 4
            writes = [
                a
                for a in acts
                if a["action"] == "input"
                and a["inputs"]["label"] in {v["inputs"]["label"] for v in reads}
            ]
            assert len(writes) == 4 and max(a["sequence"] for a in reads) < min(
                a["sequence"] for a in writes
            )
        if oa and success and family != "purchase":
            a = next(a for a in acts if a["action"] == "read")
            alt = [
                v
                for v in alternatives(a)
                if family == "message-transfer" or v.startswith("Paid total | ")
            ]
        rows.append(
            {
                "panel": "OpenApps" if oa else pn,
                "model": m,
                "task": t,
                "repeat": j,
                "family": family,
                "native_success": int(bool(success)),
                "delivered": int(bool(raw)),
                "sha256": h,
                "stop": stop,
                "alternatives": alt,
            }
        )
    assert len(rows) == 3100 and len(goals) == 36
    put(D / "E1c_inputs.json", {"rows": rows, "plans": plans, "goals": goals})


if __name__ == "__main__":
    ws()
    free()
