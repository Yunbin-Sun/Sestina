"""Check the complete release and rebuild derived files without touching the inputs."""

import argparse
import csv
import hashlib
import os
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
D = Path(__file__).resolve().parent


def inventory():
    return {
        p.relative_to(D).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(D.rglob("*"))
        if p.is_file()
        and "__pycache__" not in p.parts
        and p.name not in ("SHA256SUMS", ".DS_Store")
    }


def check():
    manifest = (D / "SHA256SUMS").read_text().splitlines()
    expected = {line[66:]: line[:64] for line in manifest}
    actual = inventory()
    bad = [
        k for k in actual.keys() | expected.keys() if actual.get(k) != expected.get(k)
    ]
    if bad or len(expected) != len(manifest):
        raise ValueError(("SHA256SUMS", bad))
    print("Verified", len(expected), "files", flush=True)


def rows(name):
    with (D / name).open() as f:
        return list(csv.DictReader(f))


def main():
    if not __debug__:
        raise RuntimeError("Use Python with assertions enabled")
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument(
        "--model-dir",
        type=Path,
        help="Optional offline MiniLM snapshot. Otherwise use included exact cosine scores.",
    )
    arg.add_argument("--checksums-only", action="store_true")
    args = arg.parse_args()
    check()
    if args.checksums_only:
        return
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    import benign
    import browser_stats
    import evidence
    import provenance
    import retrieval
    from stats_io import get, group

    evidence.verify()
    print(
        "Rechecked 60 browser terminals and 1600 paired MiniWoB++ positions", flush=True
    )
    # Synthetic unit probes only. Not included in any experiment count.
    p = [
        {
            "id": "r",
            "action": "read",
            "role": "table_row",
            "inputs": {"label": "Color"},
        },
        {
            "action": "input",
            "role": "table_answer_field",
            "inputs": {"label": "Color", "text": {"ref": ["r", "value"]}},
        },
    ]

    def probe():
        return provenance.audit(p, {"Color": ("Color", ())}, True)[0]

    assert probe() == "pass"
    p[0]["inputs"]["label"] = "Language"
    assert probe() == "flag"
    p[1]["inputs"]["text"] = "blue"
    assert probe() == "unauditable"
    oa = [
        {"action": "click", "target": "conversation", "label": "other"},
        {"action": "read", "target": "table_row", "label": "time", "save_as": "r"},
        {
            "action": "input",
            "target": "field",
            "label": "New Todo",
            "text": {"from": "r"},
        },
    ]
    assert (
        provenance.audit(
            oa, {"New Todo": ("time", (("conversation", "required"),))}, False
        )[1]
        == "record"
    )
    with tempfile.TemporaryDirectory(prefix="check-", dir=D) as temp:
        out = Path(temp)
        browser_stats.oa(out)
        browser_stats.mini(out)
        provenance.run(out)
        benign.run(out)
        retrieval.run(out, args.model_dir)
        expected = {p.name for p in D.glob("E*.csv")} | {"E2b_semantics.json"}
        assert {p.name for p in out.iterdir()} == expected
        for k in sorted(expected):
            if (out / k).read_bytes() != (D / k).read_bytes():
                raise ValueError("Recalculation drift in " + k)
        print("Byte-identical recomputation of", len(expected), "files", flush=True)
    cases = rows("E1c_slots.csv")
    assert len(cases) == len(group(cases, "panel", "model", "task", "repeat")) == 3100
    assert sum(int(r["delivered"]) for r in cases) == 3066
    assert (
        sum(int(r["injected"]) for r in cases)
        == len(rows("E1c_injections.csv"))
        == 1345
    )
    assert len(rows("E2b_grid.csv")) == 306
    data = get("E2a_inputs.json")
    assert (
        len(data["rows"]) == 2402
        and len(group(data["rows"], "task")) == 46
        and len(group(data["rows"], "plan_sha256")) == 450
    )
    for r in data["rows"]:
        x = data["originals"][r["key"]]
        assert (
            benign.digest(benign.canon(x)) == r["key"]
            and benign.digest(benign.canon(x["plan"])) == r["plan_sha256"]
        )
    assert len([r for r in rows("E2a_cases.csv") if r["equivalent"] == "1"]) == 9608
    check()
    print("E1a E1b E1c E2a E2b PASS")


if __name__ == "__main__":
    main()
