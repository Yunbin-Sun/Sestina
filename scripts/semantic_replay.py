"""Re-evaluate available drafts, then rebuild the frozen diagnostic tables."""
import csv
from itertools import chain
import json
from pathlib import Path
import sys

D = Path("experiments/validator_semantics_v1").resolve()
sys.path.insert(0, str(D))
import study
from study import cases


def main():
    out = Path("diagnostics")
    out.mkdir()
    with (D / "results/paired.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        for key in ("gold", "wrong", "common", "sinks", "refs0", "refs12",
                    "bindings", "codes0", "codes1", "codes2"):
            row[key] = json.loads(row[key])
        row["v0_reconciled"] = int(row["v0_reconciled"])

    # Historical browser drafts cannot be reconstructed from digests.
    inputs = cases.read(cases.K / "E2a_inputs.json")
    rebuilt = [study.evaluate(c) for c in chain(cases.local(), cases.controlled(inputs))]
    available = {"local", "sentence", "B1", "B2", "B3", "B4", "S"}
    assert len(rebuilt) == 8893
    # Use the study's canonical JSON and CSV encodings for nested fields.
    study.write(out / "available.csv", rebuilt)
    with (out / "available.csv").open(newline="") as a, (D / "results/paired.csv").open(newline="") as b:
        expected = (r for r in csv.DictReader(b) if r["group"] in available)
        for actual, saved in zip(csv.DictReader(a), expected, strict=True):
            assert actual == saved, (saved["uid"], [k for k in saved if actual[k] != saved[k]])
    study.stats(rows, out)
    study.write(out / "controls.csv", study.check())
    for name in ("metrics", "slices", "stages", "transitions", "controls"):
        file = name + ".csv"
        assert (out / file).read_bytes() == (D / "results" / file).read_bytes(), file
    print(f"Re-evaluated {len(rebuilt)} rows, rebuilt tables from {len(rows)} rows.")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable Python assertions")
    main()
