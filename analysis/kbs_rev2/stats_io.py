import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D / "runtime"))


def get(name):
    return json.loads((D / name).read_bytes())


def save(out, name, rows):
    with (out / (name + ".csv")).open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def group(rows, *keys):
    d = defaultdict(list)
    for r in rows:
        d[tuple(r[k] for k in keys)].append(r)
    return dict(sorted(d.items()))


def boot(a):
    a = np.array(a, dtype=float)
    samples = np.random.default_rng(7102).integers(len(a), size=(10000, len(a)))
    return np.quantile(a[samples].mean(axis=1), [0.025, 0.975]).round(8).tolist()
