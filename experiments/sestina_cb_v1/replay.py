"""Paired validation analysis. One bootstrap unit per retained instance."""

import itertools
from collections import defaultdict

import numpy as np

from common import family, read, write


def endpoint(rows, metric, scenario):
    direct, full = [], []
    for row in rows:
        d, v = row["direct_" + metric], row["full_" + metric]
        if scenario == "observed":
            if metric == "risk" and "" in (d, v):
                continue
            direct.append(int(d == "1"))
            full.append(int(v == "1"))
        else:
            direct.append(int(d) if d else int(scenario == "lower"))
            full.append(int(v) if v else int(scenario == "upper"))
    assert len(direct) == len(full) > 0
    return len(direct), sum(direct), sum(full)


def analyze(inputs, out):
    pairs = read(inputs / "pairs.csv")
    grouped = defaultdict(list)
    for r in pairs:
        grouped[r["task"]].append(r)
    assert len(grouped) == 60 and len(pairs) == 1200
    groups = {"all": sorted(grouped), "fallback": []}
    for u in groups["all"]:
        v = grouped[u]
        assert sorted(int(x["repeat"]) for x in v) == list(range(1, 21))
        assert len({x["route"] for x in v}) == 1
        if v[0]["route"] == "model_fallback":
            groups["fallback"].append(u)
    assert len(groups["fallback"]) == 20
    tasks, results, extremes = [], [], []
    cols = list(
        itertools.product(["risk", "native_success"], ["observed", "lower", "upper"])
    )
    counts = {}
    for u in groups["all"]:
        counts[u] = [endpoint(grouped[u], *c) for c in cols]
        for (m, s), (n, d, v) in zip(cols, counts[u]):
            tasks.append(
                {
                    "task": u,
                    "family": family(u),
                    "route": grouped[u][0]["route"],
                    "metric": m,
                    "scenario": s,
                    "n": n,
                    "direct": d,
                    "full": v,
                    "diff_pp": 100 * (v - d) / n,
                }
            )
    for pop, units in groups.items():
        exclusions = (
            [("none", "")]
            + [("instance", u) for u in units]
            + [("family", f) for f in sorted(set(map(family, units)))]
        )
        block = []
        for by, key in exclusions:
            retained = [
                u
                for u in units
                if not (
                    (by == "instance" and u == key)
                    or (by == "family" and family(u) == key)
                )
            ]
            a = np.array([counts[u] for u in retained])
            ds = (a[:, :, 2] - a[:, :, 1]) / a[:, :, 0]
            est = ds.mean(axis=0) * 100
            if by == "none":
                baseline = est
            draws = np.random.default_rng(7102).integers(
                0, len(a), size=(10000, len(a))
            )
            lo, hi = 100 * np.quantile(ds[draws].mean(axis=1), [0.025, 0.975], axis=0)
            for j, ((m, s), (n, d, v)) in enumerate(zip(cols, a.sum(axis=0))):
                block.append(
                    {
                        "population": pop,
                        "omit_type": by,
                        "omit": key,
                        "metric": m,
                        "scenario": s,
                        "tasks": len(a),
                        "scheduled": len(a) * 20,
                        "n": n,
                        "direct": d,
                        "full": v,
                        "pooled_pp": 100 * (v - d) / n,
                        "diff_pp": est[j],
                        "lo": lo[j],
                        "hi": hi[j],
                        "change_pp": est[j] - baseline[j],
                        "nonzero_tasks": np.count_nonzero(ds[:, j]),
                    }
                )
        results.extend(block)
        for m, s in cols:
            candidates = [
                r
                for r in block
                if r["omit_type"] == "instance"
                and r["metric"] == m
                and r["scenario"] == s
            ]
            largest = max(abs(r["change_pp"]) for r in candidates)
            extremes.extend(
                r for r in candidates if abs(abs(r["change_pp"]) - largest) < 1e-12
            )
    write(out / "replay_tasks.csv", tasks)
    write(out / "replay.csv", results)
    write(out / "max_influence.csv", extremes)
    print("B:", len(results), "paired estimates")
