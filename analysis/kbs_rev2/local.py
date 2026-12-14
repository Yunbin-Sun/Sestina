"""Read-only archive paths. Invoke from the TGVP root with PYTHONPATH=src."""

import hashlib
import json
from pathlib import Path

D = Path(__file__).resolve().parent
A = D.parent
R = Path("runs/kbs_rev2_zeroapi_replays").resolve()
M = Path("runs/four_experiment_formal_budget/schedule/materials")
B = {
    "M1": "p1_m1_luna_none",
    "M2": "p2_m2_luna_medium",
    "M3": "p2_m3_sol_none",
    "P3a": "p3a_sol_medium",
    "P3b": "p3b_astra_low",
    "P4": "p4_astra_high",
    "M4": "b3_m4_ds3_thinking",
    "M5": "b4_m5_or2_qwen72b",
}


def batch(model, oa=False, task=""):
    key = B[model]
    if not oa and model == "P3b":
        key = "p3c_astra_low"
    suffix = (
        (
            "openapps_"
            + (
                "all36"
                if model != "M1"
                else "e1"
                if task.startswith("e1-")
                else "orig24"
            )
        )
        if oa
        else "miniwob_l120"
    )
    return (
        Path("runs/kbs_" + key + "_" + suffix + ("_direct" if model == "M4" else ""))
        / "slots"
    )


def get(p):
    return json.loads(Path(p).read_bytes())


def put(p, obj):
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, sort_keys=True) + "\n")


def sha(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


def events(f):
    (file,) = f.glob("attempt-*.jsonl")
    return list(map(json.loads, file.read_bytes().splitlines()))


def panel():
    return {
        x["instance_id"]: x for x in get("configs/kbs-miniwob-ma-40.json")["instances"]
    }


def screens():
    from dataclasses import asdict

    from tgvp.kbs_react import KBSMiniWoBSession
    from tgvp.miniwob_env import catalog_screen
    from tgvp.native_task_catalog import screen_sha256

    rows = {}
    for name, source in [
        ("main", M / "main/instances.json"),
        ("replication", M / "replication/instances.json"),
        ("extension", "configs/kbs-miniwob-ma-40.json"),
    ]:
        for r in get(source)["instances"]:
            k = r["instance_id"]
            row = {
                i: r[i] for i in ["task", "seed", "first_screen_sha256", "data_mode"]
            }
            if k in rows:
                assert row == {i: rows[k][i] for i in row}
            rows.setdefault(k, row | {"cohorts": []})["cohorts"].append(name)
    for task in sorted({r["task"] for r in rows.values()}):
        s = KBSMiniWoBSession(task, data_mode="test")
        try:
            print(task, s.versions, flush=True)
            for k, r in rows.items():
                if r["task"] != task:
                    continue
                assert r["data_mode"] == "test"
                page = s.reset(r["seed"])
                assert (
                    screen_sha256(catalog_screen(task, page))
                    == r["first_screen_sha256"]
                ), k
                r["page"] = asdict(page)
        finally:
            s.close()
    put(D / "E2b_screens.json", rows)


if __name__ == "__main__":
    screens()
