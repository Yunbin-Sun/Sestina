"""Read-only journal inventory. One source attempt per row, never a replay or a revision."""

import os, json, hashlib, csv, re
from pathlib import Path
from collections import Counter

D = Path(__file__).resolve().parent
R = Path("runs")
B = R / "four_experiment_formal_budget"
LUNA = "gpt-6-luna"
included = set(
    [
        "runs/kbs_p1_m1_luna_none_miniwob_l120",
        "runs/kbs_p1_m1_luna_none_openapps_e1",
        "runs/kbs_p1_m1_luna_none_openapps_orig24",
        "runs/kbs_p2_m2_luna_medium_miniwob_l120",
        "runs/kbs_p2_m2_luna_medium_openapps_all36",
        "runs/kbs_p2_m3_sol_none_miniwob_l120",
        "runs/kbs_p2_m3_sol_none_openapps_all36",
        "runs/kbs_p3a_sol_medium_miniwob_l120",
        "runs/kbs_p3a_sol_medium_openapps_all36",
        "runs/kbs_p3b_astra_low_openapps_all36",
        "runs/kbs_p3c_astra_low_miniwob_l120",
        "runs/kbs_p4_astra_high_miniwob_l120",
        "runs/kbs_p4_astra_high_openapps_all36",
        "runs/kbs_p4_m2_luna_medium_miniwob_baselines_l120",
        "runs/kbs_p4_m2_luna_medium_openapps_all36_baselines",
        "runs/kbs_b4_m5_or2_qwen72b_openapps_all36",
        "runs/kbs_b4_m5_or2_qwen72b_miniwob_l120",
        "runs/kbs_b3_m4_ds3_thinking_openapps_all36_direct",
        "runs/kbs_b3_m4_ds3_thinking_miniwob_l120_direct",
    ]
)
files = {}
inventory = []
aliases = []


def sha(b):
    return hashlib.sha256(b if isinstance(b, bytes) else b.encode()).hexdigest()


def load(p):
    b = p.read_bytes()
    files[str(p)] = sha(b)
    return json.loads(b)


def save(p, rows):
    with p.open("x") as f:
        if rows:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)


def event_dirs():
    for root, dirs, files_ in os.walk(R):
        if "slots" in dirs:
            dirs.remove("slots")
        if "events" in dirs:
            dirs.remove("events")
            yield Path(root) / "events"


def sources():
    # Physical main archives, using the effective symlink index for selection.
    effective = {p.resolve() for p in (B / "main-effective-runtime/events").iterdir()}
    assert len(effective) == 10760
    for root in sorted(event_dirs()):
        if root == B / "main-effective-runtime/events":
            continue
        first = sorted(root.glob("*/001-started.json"))
        nr = 0
        for file in first:
            start = json.loads(file.read_bytes())
            if start.get("source", start.get("response_source")) != "real":
                continue
            nr += 1
            d = file.parent
            panel = "older"
            if root.parent.parent == B:
                panel = (
                    "replication"
                    if "replication" in str(root)
                    else "main"
                    if d.resolve() in effective
                    else "superseded"
                )
            if root.parent.name == "openapps_transfer_formal_main_20261202":
                panel = "original"
            yield d, panel, start
        inventory.append(
            dict(
                source=str(root),
                kind="events",
                scheduled="",
                observed=len(first),
                real=nr,
                unstarted="",
            )
        )
    for manifest in sorted(R.glob("kbs_*/manifest.json")):
        d = manifest.parent
        m = load(manifest)
        assert m["source"] == "real" and not m["smoke"]
        slots = set(m["slots"])
        actual = 0
        count = 0
        for sub in sorted((d / "slots").iterdir()):
            if not sub.is_dir():
                continue
            assert sub.name in slots
            t, arm, _ = sub.name.split("__")
            result = sub / "result.json"
            n = load(result)["attempt"] if result.exists() else None
            attempts = sorted(sub.glob("attempt-*.jsonl"))
            actual += bool(attempts)
            if n is not None:
                assert sub / f"attempt-{n:04d}.jsonl" in attempts
            for p in attempts:
                count += 1
                panel = (
                    "extension"
                    if str(d) in included and n and p.name == f"attempt-{n:04d}.jsonl"
                    else "other_attempt"
                )
                yield p, panel, dict(instance_id=t, method=arm, settings=m["settings"])
        inventory.append(
            dict(
                source=str(d),
                kind="slots",
                scheduled=len(slots),
                observed=actual,
                real=count,
                unstarted=len(slots) - actual,
            )
        )


def read_events(p):
    if p.is_file():
        b = p.read_bytes()
        es = [json.loads(x) for x in b.splitlines() if x.strip()]
        assert all(e.get("slot_id", p.parent.name) == p.parent.name for e in es)
        return es, sha(b)
    es = []
    inputs = []
    for f in sorted(p.glob("*.json")):
        if f.stem.partition("-")[2] in {
            "started",
            "route",
            "candidate",
            "first_draft",
            "validation",
            "delivery",
            "first_screen",
            "reset",
            "outcome",
            "malformed_response",
            "request_started",
        }:
            b = f.read_bytes()
            es.append(json.loads(b))
            inputs.append([f.name, sha(b)])
    return es, sha(json.dumps(inputs))


def records():
    seen = {}
    old = {}
    for p, panel, start in sources():
        es, checksum = read_events(p)
        if checksum in seen:
            aliases.append(dict(source=str(p), same_as=seen[checksum]))
            continue
        seen[checksum] = str(p)

        def first(kind):
            return next((e for e in es if e["kind"] == kind), {})

        settings = start.get("settings", {})
        arm = start["method"]
        t = start.get("instance_id") or start.get("start_id") or start.get("task_id")
        if not t:
            mp = p.parent.parent / "manifest.json"
            if mp not in old:
                old[mp] = {s["run_id"]: s for s in load(mp)["slots"]}
            slot = old[mp][start["run_id"]]
            t = f"{slot['task']}-{slot['data_mode']}-{slot['seed']}"
        fam = re.split("-(?:test|train)-", t)[0]
        if t.startswith("e1-"):
            fam = "message"
        elif t.startswith("purchase-") or "console_table" in t:
            fam = "purchase"
        elif t.startswith("order_answer-") or t == "label_printer_price":
            fam = "order"
        raw_events = [
            e
            for e in es
            if e["kind"] in ["first_draft", "candidate"] and e.get("version", 1) == 1
        ]
        assert len(raw_events) <= 1, p
        outer = next(
            (
                e
                for e in es
                if e["kind"] == "malformed_response" and e.get("phase") == "first_draft"
            ),
            {},
        )
        draft = raw_events[0] if raw_events else outer
        raw = draft.get("raw") or ""
        assert draft.get("raw_sha256", sha(raw)) == sha(raw)
        route = first("route").get("path", "")
        origin = (
            "template"
            if route in ["template_rule", "template"]
            or draft.get("origin") == "template_rule"
            else "model"
        )
        decision = [
            e for e in es if e["kind"] == "validation" and e.get("version") == 1
        ]
        assert len(decision) <= 1, p
        model = (
            settings.get("model")
            or first("request_started").get("request", {}).get("model")
            or LUNA
        )
        reset = first("reset") or first("workspace")
        goal = reset.get("goal", "")
        delivery = first("delivery") or first("delivered_plan")
        rec = dict(
            source=str(p),
            source_hash=checksum,
            panel=panel,
            instance=t,
            workflow=fam,
            model=model,
            effort=settings.get("reasoning_effort", "legacy"),
            method=arm,
            temperature=start.get("temperature", settings.get("temperature", "")),
            origin=origin if raw else "none",
            route=route,
            raw_sha=sha(raw) if raw else "",
            gate=int(bool(outer and not raw_events)),
            delivered=int(bool(delivery)),
            stop=first("slot_finished").get("stop_reason")
            or first("outcome").get("reason")
            or first("outcome").get("stop_reason")
            or first("outcome").get("outcome", ""),
        )
        if len(rec["stop"]) > 100:
            rec["stop"] = "long_error_" + sha(rec["stop"])
        yield (
            rec,
            raw,
            goal,
            reset.get("first_screen_sha256"),
            decision[0] if decision else {},
        )


if __name__ == "__main__":
    counts = Counter()
    for r, raw, g, h, v in records():
        counts[
            r["panel"],
            r["workflow"]
            if r["workflow"] in ["read-table-2", "order", "purchase", "message"]
            else "other",
        ] += 1
    print(counts, len(aliases))
