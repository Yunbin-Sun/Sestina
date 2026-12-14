"""Read the scheduled slots only, without importing any experiment runner."""

import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PHASE = (
    Path.home() / ".codex/worktrees/phase-c-offline-pse/TGVP/paper_polished/kbs_phase_c_stats/provenance.json"
)
PIN = "6d85785929541b96dfc3acf8f1bee3839f97c4d1c59c7249b981e400c134f414"
POSITIONS = {
    "main": "c1207c221aeea503c2d4141b728b338aa2fd5d7c0507d8e5b7f3b870ff44e813",
    "replication": "d66fbc8e6ab5a9b2beb21512ac6136529253d9f8ac57eb450e5d164d8ef29c5a",
}
TABLE, CARD, ORDER, MSG = "read-table-2", "purchase", "order_answer", "message_body_to_todo"
FAMILIES = (TABLE, CARD, ORDER, MSG)
inputs = {}


def digest(b):
    return hashlib.sha256(b if isinstance(b, bytes) else b.encode()).hexdigest()


def canon(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def read(path, pin=None):
    rel = str(path.relative_to(ROOT))
    raw = path.read_bytes()
    checksum = digest(raw)
    assert pin is None or checksum == pin, rel
    assert inputs.setdefault(rel, checksum) == checksum
    return raw


def load(path, pin=None):
    return json.loads(read(path, pin))


def phase_index():
    if PHASE.is_file():
        data = PHASE.read_bytes()
        assert digest(data) == PIN
        prov = json.loads(data)
        return prov["included"], prov["sources_sha256"]
    stored = json.loads((HERE / "inputs.json").read_bytes())
    assert stored["phase_sha256"] == PIN
    return stored["batches"], stored["files"]


def record(panel, task, family, slot, path, events, stop, screen_hash=None):
    def items(kind):
        return [e for e in events if e["kind"] == kind]

    drafts = [e for e in events if e["kind"] in ("first_draft", "candidate") and e.get("version", 1) == 1]
    verdicts = [e for e in items("validation") if e["version"] == 1]
    assert len(drafts) <= 1 and len(verdicts) <= 1
    raw = drafts[0]["raw"] if drafts else ""
    if drafts:
        assert drafts[0].get("raw_sha256", digest(raw)) == digest(raw)
    v = verdicts[0] if verdicts else {}
    assert not v or raw
    acts = [
        e["action"] if isinstance(e["action"], dict) else e
        for e in events
        if e["kind"] in ("plan_action", "action")
    ]
    page = items("first_screen")[0]["page"] if items("first_screen") else acts[0]["before"] if acts else None
    if v.get("decision", "").startswith("accept"):
        assert acts and page and not any(i["severity"] == "error" for i in v["issues"])
        deliver = items("delivered_plan") + items("delivery")
        assert len(deliver) == 1 and deliver[0]["raw"] == raw
        if items("workspace"):
            assert items("workspace")[0]["goal"] == page["instruction"]
    return {
        "id": slot,
        "panel": panel,
        "task": task,
        "family": family,
        "source": str(path.relative_to(ROOT)),
        "stop": stop,
        "raw": raw,
        "v": v,
        "acts": acts,
        "page": page,
        "screen_hash": screen_hash,
    }


def mini():
    for panel, pin in POSITIONS.items():
        file = ROOT / "runs/formal_four_experiment_statistics.rLRki1" / (panel + "_positions.json")
        for r in load(file, pin):
            if (r["method"], r["task"], r["temperature"]) != ("tgvp", TABLE, 0.7):
                continue
            d = (
                ROOT
                / "runs/four_experiment_formal_budget"
                / ("main-effective-runtime" if panel == "main" else "replication-runtime")
                / "events"
                / r["run_id"]
            )
            events = [
                load(p)
                for p in sorted(d.glob("*.json"))
                if p.stem.split("-", 1)[1]
                in {"candidate", "validation", "action", "first_screen", "delivery"}
            ]
            assert all(e["run_id"] == r["run_id"] for e in events)
            rec = record(panel, r["instance_id"], TABLE, panel + "/" + r["run_id"], d, events, r["reason"])
            if rec["raw"]:
                assert digest(rec["raw"]) == r["first"]["raw_sha256"]
            assert rec["v"] == {k: v for k, v in (r["validations"] or [{}])[0].items() if k != "evidence"}
            yield rec


def records(batches, hashes):
    yield from mini()

    def frozen(p):
        return read(p, hashes[str(p.relative_to(ROOT))])

    d = ROOT / "runs/openapps_transfer_formal_main_20261202/events"
    for folder in sorted(d.glob("*--A")):
        task = folder.name.split("--")[0]
        events = [json.loads(frozen(p)) for p in sorted(folder.glob("*.json"))]
        assert events[0]["source"] == "real" and events[0]["method"] == "A"
        assert events[0]["start_id"] == task
        yield record(
            "original",
            task,
            task.split("-")[0],
            "original/" + folder.name,
            folder,
            events,
            events[-1].get("reason")
            or events[-1].get("stop_reason")
            or events[-1].get("stop")
            or events[-1].get("outcome"),
        )

    for batch in batches:
        folder = ROOT / batch
        man = json.loads(frozen(folder / "manifest.json"))
        assert not man["smoke"] and man["source"] == "real"
        for slot in man["slots"]:
            t, arm, _ = slot.split("__")
            if arm != "tgvp" or ("miniwob" in batch and not t.startswith(TABLE + "-test-")):
                continue
            fam = TABLE if t.startswith(TABLE) else MSG if t.startswith("e1-") else t.split("-")[0]
            sub = folder / "slots" / slot
            result = json.loads(frozen(sub / "result.json"))
            journal = sub / f"attempt-{result['attempt']:04d}.jsonl"
            es = [json.loads(line) for line in frozen(journal).splitlines()]
            assert all(e.get("slot_id", slot) == slot for e in es)
            screen = next((e["first_screen_sha256"] for e in es if e["kind"] == "reset"), None)
            yield record(
                "extension", t, fam, folder.name + "/" + slot, journal, es, result.get("stop_reason"), screen
            )
