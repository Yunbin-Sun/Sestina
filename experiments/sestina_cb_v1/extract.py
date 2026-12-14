"""Read only selected local archives. Never imports a planner, model or browser."""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from common import HERE, dump, family, frozen, hashes, read, sha, write

MODELS = {
    ("gpt-6-luna", "none"): "M1",
    ("gpt-6-luna", "medium"): "M2",
    ("gpt-6-sol", "none"): "M3",
    ("gpt-6-sol", "medium"): "P3a",
    ("gpt-6.2-astra", "low"): "P3bc",
    ("gpt-6.2-astra", "high"): "P4",
    ("deepseek-flash", "none"): "M4",
    ("qwen/qwen-2.5-72b-instruct", "none"): "M5",
}


def main():
    frozen()
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=HERE.parents[1])
    parser.add_argument(
        "--phase",
        type=Path,
        default=Path.home() / ".codex/worktrees/phase-c-offline-pse/TGVP",
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    files = {}
    for name, digest in hashes(HERE / "SOURCES.sha256").items():
        path = args.phase / name[8:] if name.startswith("phase-c/") else root / name
        assert sha(path.read_bytes()) == digest, name
        files[path.name] = path
    prov = json.loads(files["provenance.json"].read_bytes())
    features = {}
    for r in read(files["plan_features.csv"]):
        if r["panel"] not in ("main", "replication", "all30"):
            continue
        key = r["panel"], r["model"], r["arm"], r["task"], int(r["repeat"])
        assert key not in features
        features[key] = r
    assert len(features) == 12320
    pairs = read(files["paired_validation.csv"])
    paired = {(r["task"], int(r["repeat"])): r for r in pairs}
    assert len(paired) == len(pairs) == 1200
    checked = set()
    material, screens, logs = [], defaultdict(set), {}

    def load(path, verify=False):
        name = str(path.relative_to(root))
        data = path.read_bytes()
        logs[name] = sha(data)
        if verify:
            assert logs[name] == prov["sources_sha256"][name], name
        return data

    def add(key, source, start, end, budget, screen, route, success, delivery, attempt):
        r = features.pop(key)
        panel, model, arm, task, repeat = key
        assert int(r["success"]) == int(bool(success)), key
        assert int(r["delivered"]) == int(delivery), key
        assert bool(r["graph"]) == bool(r["roles"]) and (not r["graph"] or delivery)
        assert route in (
            ["free_json"] if arm == "free_json" else ["template_rule", "model_fallback"]
        )
        assert family(task) == (
            "read-table-2" if r["family"] == "read-table" else r["family"]
        )
        assert screen and start < end
        screens[task].add(screen)
        actions = [x[0] for x in json.loads(r["roles"])] if r["graph"] else None
        material.append(
            {
                "panel": panel,
                "model": model,
                "arm": arm,
                "task": task,
                "repeat": repeat,
                "run": source,
                "attempt": attempt,
                "family": family(task),
                "route": route,
                "budget": budget,
                "screen": screen,
                "start_ns": start,
                "end_ns": end,
                "success": "" if success is None else int(success),
                "delivered": int(delivery),
                "graph": r["graph"],
                "actions": json.dumps(actions, separators=(",", ":"))
                if actions is not None
                else "",
            }
        )

    for panel in ["main", "replication"]:
        for r in json.loads(files[panel + "_positions.json"].read_bytes()):
            key = r["instance_id"], r["repeat"]
            if r.get("arms"):
                row = paired[key]
                assert (
                    panel == "main"
                    and key not in checked
                    and r["first_path"] == row["route"]
                )
                checked.add(key)
                arms = r["arms"]
                ds = arms["without_validation"]["first_draft_sha256"]
                assert ds == arms["complete"]["first_draft_sha256"]
                assert int(row["draft"]) == int(bool(ds))
                for prefix, name in [
                    ("full", "complete"),
                    ("direct", "without_validation"),
                ]:
                    a = arms[name]
                    for field, val in [
                        ("risk", a["judgment"]["error_risk"]),
                        ("native_success", a["native_success"]),
                        ("delivered", a["delivered"]),
                    ]:
                        assert row[prefix + "_" + field] == (
                            "" if val is None else str(int(val))
                        )
            if (
                r["temperature"] != 0.7
                or r["task"] == "search-engine"
                or r["method"] not in ("free_json", "tgvp")
            ):
                continue
            name = r["outcome_event"].split("/runs/", 1)[1]
            path = root / "runs" / name
            start, reset, end = [
                json.loads(load(p))
                for p in (
                    path.parent / "001-started.json",
                    path.parent / "002-reset.json",
                    path,
                )
            ]
            assert start["run_id"] == reset["run_id"] == end["run_id"] == r["run_id"]
            assert start["repeat"] == r["repeat"] and start["instance_id"] == key[0]
            assert end["success"] == r["success"]
            add(
                (panel, "M1", r["method"], *key),
                r["run_id"],
                start["at_ms"] * 10**6,
                end["at_ms"] * 10**6,
                reset["clock"]["limit_ms"] // 1000,
                reset["first_screen_sha256"],
                r["first_path"],
                r["success"],
                bool(r.get("delivery")),
                1,
            )
    assert checked == paired.keys()

    for name in prov["included"]:
        if "miniwob" not in name:
            continue
        folder = root / name
        meta = json.loads(load(folder / "manifest.json", True))
        assert meta["source"] == "real" and not meta["smoke"]
        settings = meta["settings"]
        model = MODELS[settings["model"], settings["reasoning_effort"]]
        for slot in meta["slots"]:
            task, arm, idx = slot.split("__")
            if task.startswith("search-engine") or arm not in ("tgvp", "free_json"):
                continue
            path = folder / "slots" / slot
            x = json.loads(load(path / "result.json", True))
            lines = load(
                path / (f"attempt-{x['attempt']:04d}.jsonl"), True
            ).splitlines()
            start, end = json.loads(lines[0]), json.loads(lines[-1])
            assert start["kind"] == "reset" and end["kind"] == "slot_finished"
            assert slot == start["slot_id"] == x["slot_id"] == end["slot_id"]
            assert x["complete"] and x["effective_episode_max_time_s"] == 120
            assert x["native_success"] == end["native_success"] in (0, 1)
            add(
                ("all30", model, arm, task, int(idx) + 1),
                folder.name + "/" + slot,
                start["reset_started_ns"],
                end["monotonic_ns"],
                120,
                start["first_screen_sha256"],
                x["route"],
                x["native_success"],
                x["delivered"],
                x["attempt"],
            )
    assert (
        not features
        and len(screens) == 76
        and all(len(v) == 1 for v in screens.values())
    )
    assert len(set.union(*screens.values())) == 76
    material.sort(
        key=lambda r: (r["panel"], r["model"], r["arm"], r["task"], r["repeat"])
    )
    args.out.mkdir(parents=True, exist_ok=False)
    write(args.out / "runs.csv", material)
    write(
        args.out / "pairs.csv",
        sorted(pairs, key=lambda r: (r["task"], int(r["repeat"]))),
    )
    dump(
        args.out / "source_check.json",
        {
            "files": len(logs),
            "pairs": len(checked),
            "runs": len(material),
            "sorted_path_hashes_sha256": sha(json.dumps(logs, sort_keys=True).encode()),
        },
    )
    print("Input checks passed", len(material), len(pairs), len(logs))


if __name__ == "__main__":
    main()
