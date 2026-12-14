"""Run or verify the experiment locally with Python 3.11+, -B -S. No browser or API."""

import csv
import io
import json
import os
import sys
from collections import Counter
from pathlib import Path

from archive_input import (
    CARD,
    HERE,
    MSG,
    ORDER,
    PIN,
    ROOT,
    TABLE,
    canon,
    digest,
    inputs,
    load,
    phase_index,
    read,
    records,
)

if not __debug__ or not sys.dont_write_bytecode:
    raise RuntimeError("Require assertions and -B")
if sys.argv[1:] not in (["--verify"], ["--build"]):
    raise SystemExit("Use --verify or --build")
verify_only = sys.argv[1:] == ["--verify"]


def guard(event, args):
    if (
        event.startswith(
            ("socket.", "subprocess.", "os.exec", "os.spawn", "os.posix_spawn", "sqlite3.connect")
        )
        or event == "os.system"
    ):
        raise PermissionError(event)
    if (
        event == "open"
        and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)
        and (verify_only or Path(args[0]).resolve().parent != HERE)
    ):
        raise PermissionError(str(args[0]))


sys.addaudithook(guard)
import inject
import oracle
import summarize
import validators

expected = {(TABLE, "S"): 25, (TABLE, "R-S"): 1063, (CARD, "S"): 479, (ORDER, "L"): 480, (MSG, "L"): 355}
protocol_hash = "5f55a0aa85f48886a32a3cbe904276ecff9a1c8b5e32dadd7059728efefd80cb"


def selected(rows):
    included = []
    excluded = []
    for r in rows:
        v = r["v"]
        base = {
            "id": r["id"],
            "family": r["family"],
            "task": r["task"],
            "panel": r["panel"],
            "source": r["source"],
            "raw_sha256": digest(r["raw"]) if r["raw"] else "",
            "archive_decision": v.get("decision", ""),
            "archive_codes": "|".join(sorted({i["code"] for i in v.get("issues", [])})),
        }
        if not v:
            reason = "no_draft" if not r["raw"] else "no_validation"
        elif v["decision"] not in validators.PASS:
            reason = "not_accepted"
        else:
            pid, c, reason = inject.choose(r)
            if not reason:
                stratum = "S" if c["strict"] else "R-S" if r["family"] in (TABLE, CARD) else "L"
                included.append(
                    (
                        r,
                        dict(
                            **base,
                            plan_sha256=pid,
                            stratum=stratum,
                            in_R=int(stratum != "L"),
                            in_S=int(stratum == "S"),
                            in_L=int(stratum == "L"),
                            **c,
                        ),
                    )
                )
                continue
        excluded.append(dict(**base, reason=reason, archive_stop=r["stop"]))
    assert Counter((m["family"], m["stratum"]) for _, m in included) == expected
    assert len(excluded) == 718
    return included, excluded


def mixed_controls(rows, engine):
    pages = {
        r["screen_hash"]: r["page"]
        for r in rows
        if r["screen_hash"] and r["page"] and r["v"].get("decision") == "accept"
    }
    for r in rows:
        codes = {i["code"] for i in r["v"].get("issues", [])}
        if not codes > {"wrong_source"}:
            continue
        assert r["family"] == TABLE
        reused = not bool(r["page"])
        if reused:
            r = dict(r, page=pages[r["screen_hash"]])
        a = validators.replay(engine, r)
        yield dict(id=r["id"], reused_screen=int(reused), screen_sha256=r["screen_hash"], **a)


def csv_text(rows):
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: canon(v) if isinstance(v, (dict, list)) else v for k, v in row.items()})
    return buf.getvalue()


def lines(rows):
    return "".join(canon(r) + "\n" for r in rows)


def main():
    assert digest((HERE / "PROTOCOL.md").read_bytes()) == protocol_hash
    batches, hashes = phase_index()
    cfg = Path("configs/kbs-openapps-e1-12.json")
    e1 = {s["id"]: s for s in load(ROOT / cfg, hashes[str(cfg)])["starts"]}
    rows = sorted(records(batches, hashes), key=lambda r: r["id"])
    assert len(rows) == len({r["id"] for r in rows}) == 3120
    cases, excluded = selected(rows)
    engine, edits = validators.setup()
    controls = list(mixed_controls(rows, engine))
    print("Selection", len(cases), len(excluded), "mixed controls", len(controls), flush=True)
    results = []
    changes = []
    for r, c in cases:
        try:
            p = json.loads(r["raw"])
            variant = inject.apply(p, c)
            raw = canon(variant)
            proof = oracle.verify(r, p, json.loads(raw), c, e1)
            original = validators.replay(engine, r)
            paired = validators.compare(engine, r, raw, c["sink"], proof["sink_index"])
            changes.append(
                {
                    "id": c["id"],
                    "plan_sha256": c["plan_sha256"],
                    "path": c["path"],
                    "old": c["old"],
                    "new": c["new"],
                    "variant_sha256": digest(raw),
                }
            )
            result = {k: c[k] for k in ("id", "family", "task", "panel", "stratum", "plan_sha256", "sink")}
            result.update(variant_sha256=digest(raw), **proof, **original, **paired)
            results.append(result)
        except Exception:
            print("Aborted at", c["id"], file=sys.stderr)
            raise
    for mod in list(sys.modules.values()):
        p = getattr(mod, "__file__", None)
        if p and Path(p).resolve().is_relative_to(ROOT / "src/tgvp"):
            read(Path(p).resolve())
    for f in ["kbs_openapps_session.py", "kbs_openapps_plans.py", "kbs_plans.py"]:
        read(ROOT / "src/tgvp" / f)
    data = {
        "samples.csv": csv_text([c for r, c in cases]),
        "excluded.csv": csv_text(excluded),
        "patches.jsonl": lines(changes),
        "results.csv": csv_text(results),
        "mixed_controls.csv": csv_text(controls),
        "inputs.json": json.dumps(
            {"phase_sha256": PIN, "batches": batches, "files": inputs},
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n",
        "ablation.json": json.dumps(edits, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    }
    data.update(summarize.build(results, excluded, controls, cases, csv_text))
    sums = {k: digest(v) for k, v in data.items()}
    for p in [HERE / "PROTOCOL.md", HERE / "README.md", *HERE.glob("*.py")]:
        sums[p.name] = digest(p.read_bytes())
    data["SHA256SUMS"] = "".join(f"{sums[k]}  {k}\n" for k in sorted(sums))
    for name, contents in data.items():
        path = HERE / name
        if verify_only:
            assert path.read_bytes() == contents.encode(), name
        else:
            path.write_bytes(contents.encode())
    print("Verified" if verify_only else "Built", len(data), "files", len(inputs), "inputs")
    print(
        Counter(
            (r["family"], r["detected"], r["independent"], r["original_match"], r["non_target_match"])
            for r in results
        )
    )


if __name__ == "__main__":
    main()
