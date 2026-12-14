"""Shared, deterministic file handling. Python 3.11+, assertions required."""

import csv
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PIN = "9fe96e7a7c8c8f632ae2d592fb845581429798edde200804ca4864cc11574488"
if not __debug__:
    raise RuntimeError("Run without -O")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def hashes(path):
    return {
        name: value
        for value, name in (
            line.split("  ", 1) for line in path.read_text().splitlines()
        )
    }


def frozen():
    pins = hashes(HERE / "FROZEN.sha256")
    assert pins["PROTOCOL.md"] == PIN
    for name, value in pins.items():
        assert sha((HERE / name).read_bytes()) == value, name


def read(path):
    with path.open(encoding="utf8", newline="") as f:
        return list(csv.DictReader(f))


def write(path, rows):
    with path.open("x", encoding="utf8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def dump(path, obj):
    path.write_text(
        json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
        + "\n"
    )


def family(task):
    return (
        "click-checkboxes"
        if task.startswith("click-checkboxes")
        else task.split("-test-")[0]
    )
