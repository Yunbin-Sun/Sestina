"""Real E1 only. No planner, provider, ledger or model transport."""

import os
import sys
import time
from dataclasses import asdict

from local import A, R, batch, events, get, put, sha

from tgvp import __path__
from tgvp.experiment_manifest import digest
from tgvp.kbs_openapps_env import REVISION, load_starts, worker_workspace
from tgvp.kbs_openapps_plans import public_input
from tgvp.kbs_openapps_validation import validate
from tgvp.miniwob_execute import execute_plan

__path__.append(str(A / "kbs_rev1/src/tgvp"))
from tgvp.fences import strip_fence


def run(index, count):
    out = R / "oa_logs"
    out.mkdir(exist_ok=True)
    fence = {
        (x["task"], x["repeat"]): x
        for x in get(A / "kbs_rev1/inputs/fences.json")
        if x["model"] == "M5" and x["panel"] == "all36" and x["stage"] == 1
    }
    assert len(fence) == 60
    with worker_workspace(os.environ["OPENAPPS_CHECKOUT"]) as w:
        for start in load_starts("e1")[index::count]:
            sid = start["id"]
            for j in range(1, 6):
                dest = out / f"{sid}_{j}.json"
                if dest.exists():
                    continue
                slot = batch("M5", True) / f"{sid}__tgvp__{j:04}"
                (original,) = [
                    e["raw"]
                    for e in events(slot)
                    if e.get("phase") == "first_draft" and "raw" in e
                ]
                assert fence[sid, j]["raw"] == original
                raw = strip_fence(original)
                assert original != raw
                t = time.monotonic()
                with w.episode(start, wall_seconds=120, max_actions=24) as s:
                    screen = digest(public_input(s))
                    assert screen == get(slot / "result.json")["start_screen_sha256"]
                    plan, _, v = validate(raw, s.observe(), s.specs)
                    assert v.decision.startswith("accept"), v
                    x = execute_plan(s, plan, action_specs=s.specs)
                    terminal = s.terminal()
                    evidence = getattr(s, "score_evidence", {})
                    success = int(bool(terminal and terminal.complete_success))
                    row = {
                        "start": sid,
                        "repeat": j,
                        "validation_decision": v.decision,
                        "actions_taken": len(s.actions),
                        "native_success": success,
                        "error_type": "" if success else x.stop.code,
                        "wall_s": round(time.monotonic() - t, 6),
                        "upstream_reward": evidence.get("upstream_reward"),
                        "draft_sha256": sha(original),
                        "body_sha256": sha(raw),
                        "first_screen_sha256": screen,
                        "initial_reward": s.initial["start_reward"],
                        "stop": x.stop.code,
                    }
                    put(
                        dest,
                        {
                            "row": row,
                            "revision": REVISION,
                            "initial": s.initial,
                            "score": evidence,
                            "terminal": asdict(terminal) if terminal else None,
                            "actions": [asdict(e) for e in x.events],
                            "stop": asdict(x.stop),
                        },
                    )
                    print(sid, j, success, row["wall_s"], flush=True)


if __name__ == "__main__":
    run(*map(int, sys.argv[1:]))
