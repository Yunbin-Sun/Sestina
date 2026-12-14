from pathlib import Path
import csv, io, json, sys
from collections import defaultdict
from functools import lru_cache
import numpy as np

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE / "src"))
OUTPUT = {}
MODELS = ("M1", "M2", "M3", "P3a", "P3bc", "P4", "M4", "M5")


def read(name):
    with (BASE / "inputs" / (name + ".csv")).open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def document(name):
    return json.loads((BASE / "inputs" / (name + ".json")).read_bytes())


def group(data, *keys):
    d = defaultdict(list)
    for r in data:
        d[tuple(r[k] for k in keys)].append(r)
    return d


def save(name, rows):
    rows = list(rows)
    s = io.StringIO()
    w = csv.DictWriter(
        s, dict.fromkeys(k for r in rows for k in r), lineterminator="\n"
    )
    w.writeheader()
    w.writerows(rows)
    OUTPUT[name + ".csv"] = s.getvalue()
    return rows


def fam(task):
    if "-test-" in task:
        return (
            "checkbox"
            if task.startswith("click-checkboxes")
            else task.split("-test-")[0]
        )
    return task.rsplit("-", 1)[0]


@lru_cache(128)
def indices(n, seed):
    return np.random.default_rng(seed).integers(0, n, (10000, n), dtype=np.int64)


def infer(values, mode="iid"):
    """Resample paired whole instances. OA gives represented workflows equal mass."""
    if not values:
        return (None, None, None)
    groups = defaultdict(list)
    for task in sorted(values):
        groups[fam(task) if mode != "iid" else "all"].append(values[task])
    rng = np.random.default_rng(781231 if mode == "oa" else 7102)
    point = 0.0
    boot = np.zeros(10000)
    for f in ["purchase", "order_answer", "e1"] if mode == "oa" else sorted(groups):
        if f not in groups:
            continue
        x = groups[f]
        n = len(x)
        a = np.asarray(x)
        wt = 1 / len(groups) if mode == "oa" else n / len(values)
        ii = indices(n, 7102) if mode == "iid" else rng.integers(0, n, (10000, n))
        point += wt * a.mean()
        boot += wt * a[ii].mean(axis=1)
    return tuple(
        round(float(z), 10) for z in [point, *np.quantile(boot, [0.025, 0.975])]
    )
