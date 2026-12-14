"""Export only decisions and diagnostic counts on the original 24 Sestina starts."""

from pathlib import Path
import csv, json, sys

root = Path("runs/openapps_transfer_formal_main_20261202")
out = Path(sys.argv[1])
if (out / "original_validation.csv").exists() or (out / "search.csv").exists():
    raise FileExistsError("Use fresh export directory")
rows = []
for slot in json.loads((root / "step13-results.json").read_bytes())["slots"]:
    if slot["method"] != "A":
        continue
    events = [
        json.loads(f.read_bytes())
        for f in sorted((root / "events" / slot["run_id"]).glob("*-validation.json"))
    ]
    assert len(events) <= 1
    e = events[0] if events else dict(decision="", issues=[])
    rows.append(
        dict(
            env="openapps",
            model="M1",
            task=slot["start_id"],
            repeat=slot["repeat"],
            route="hit",
            draft=int(bool(events)),
            v1=e["decision"],
            errors1="|".join(
                i["code"] for i in e["issues"] if i["severity"] == "error"
            ),
            v2="",
            errors2="",
            delivered=int(bool(slot["delivery_version"])),
            success=int(bool(slot["success"])),
            stop=slot["stop"],
        )
    )
assert len(rows) == 120
with (out / "original_validation.csv").open("w") as f:
    w = csv.DictWriter(f, list(rows[0]))
    w.writeheader()
    w.writerows(rows)
import re

search = []
for r in json.loads(
    Path(
        "runs/formal_four_experiment_statistics.rLRki1/main_positions.json"
    ).read_bytes()
):
    if not r.get("arms") or r["task"] != "search-engine":
        continue
    a = r["arms"]["complete"]
    path = Path(a["outcome_event"])
    assert json.loads(path.read_bytes())["run_id"] == r["run_id"]
    actions = [
        json.loads(f.read_bytes())["action"]
        for f in sorted(path.parent.glob("*-action.json"))
    ]
    pages = [e["after"] for e in actions if e["role"] == "search_button"]
    assert len(pages) == int(a["delivered"])
    rank = int(
        re.search(
            r"(\d+)(?:st|nd|rd|th) search result",
            json.loads((path.parent / "003-first_screen.json").read_bytes())["page"][
                "instruction"
            ],
        )[1]
    )
    search.append(
        dict(
            task=r["instance_id"],
            repeat=r["repeat"],
            rank=rank,
            visible=sum(c["role"] == "result_link" for c in pages[0]["controls"])
            if pages
            else None,
            roles="|".join(e["role"] for e in actions),
            stop=json.loads(path.read_bytes())["reason"],
        )
    )
with (out / "search.csv").open("w") as f:
    w = csv.DictWriter(f, list(search[0]))
    w.writeheader()
    w.writerows(search)
