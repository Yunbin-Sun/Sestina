"""Independent checks from the packaged records. Does not import fitting or analysis code."""

import itertools
import json
import math
from collections import Counter, defaultdict
from statistics import median

import numpy as np

from common import HERE, family, frozen, hashes, read, sha

D = HERE / "results"
MODELS = ["base", "pse", "ase", "both"]


def check(actual, expected, tol=1e-11):
    np.testing.assert_allclose(
        np.asarray(actual, dtype=float), expected, atol=tol, rtol=0
    )


def resample(values):
    n = len(values)
    draw = np.random.default_rng(7102).choice(n, (10000, n), replace=True)
    return values[draw].mean(axis=1)


def check_time():
    fold = {r["task"]: r["fold"] for r in read(D / "folds.csv")}
    ordered = sorted(fold, key=lambda u: (family(u), sha(("7102|" + u).encode())))
    assert len(ordered) == 76 and all(
        fold[u] == str(i % 5 + 1) for i, u in enumerate(ordered)
    )
    split = {(x["cell"], x["repeat"]): x for x in read(D / "split.csv")}
    g = defaultdict(list)
    for r in read(HERE / "inputs/runs.csv"):
        cell = "|".join(r[k] for k in ("panel", "model", "arm", "task"))
        g[cell].append(r)
    assert len(split) == sum(map(len, g.values())) == 12320
    assert Counter(x["phase"] for x in split.values()) == {
        "overlap": 1239,
        "target": 6160,
        "history": 4921,
    }
    data = defaultdict(dict)
    for x in read(D / "features.csv"):
        c = x["cell"]
        rows = sorted(g[c], key=lambda v: (int(v["start_ns"]), int(v["repeat"])))
        cut = int(rows[10]["start_ns"])
        assert int(x["cut_ns"]) == cut
        assert x["fold"] == fold[x["task"]]
        for i, r in enumerate(rows):
            v = split[c, r["repeat"]]
            assert v["fold"] == x["fold"] and int(v["rank"]) == i + 1
            assert v["phase"] == (
                "target"
                if i >= 10
                else "history"
                if int(r["end_ns"]) < cut
                else "overlap"
            )
            assert all(
                r[k] == x[k]
                for k in ("panel", "arm", "task", "family", "model", "route", "budget")
            )
        h = [r for r in rows if int(r["end_ns"]) < cut]
        t = rows[10:]
        if x["mode"] == "known":
            h, t = [[r for r in z if r["success"] != ""] for z in (h, t)]
        assert len(t) == int(x["targets"]) and len(h) == int(x["history"])
        assert int(x["failures"]) == sum(r["success"] != "1" for r in t)
        check(x["delivery_rate"], sum(r["delivered"] == "1" for r in h) / len(h))
        check(x["success_rate"], sum(r["success"] == "1" for r in h) / len(h))
        for label, key in [("graph", "pse"), ("actions", "ase")]:
            counts = Counter(r[label] for r in h if r["graph"])
            n = sum(counts.values())
            assert int(x["encodable"]) == n and int(x["missing"]) == (n < 2)
            if n < 2:
                assert x[key] == ""
            else:
                check(
                    x[key],
                    math.log2(n) - sum(a * math.log2(a) for a in counts.values()) / n,
                )
        data[x["mode"]][c] = (x, t)
    assert len(data) == 3 and all(len(z) == 616 for z in data.values())
    return data


def check_fit(fit, train, test, model, imputed, prob):
    counts = Counter(r["task"] for r in train)
    assert not counts.keys() & {r["task"] for r in test}
    w = np.array([1 / counts[r["task"]] for r in train])
    w *= len(w) / w.sum()
    assert len(train) == fit["train_cells"] and len(counts) == fit["train_tasks"]
    nums = ["success_rate", "delivery_rate", "encodable", "history"]
    nums += [k for k in ("pse", "ase") if model in (k, "both")]
    cat = [
        k + "=" + v
        for k in ("route", "family", "model", "panel", "budget")
        for v in sorted({r[k] for r in train})
    ]
    assert fit["columns"] == nums + cat + (["missing"] if imputed else [])
    allrows = train + test
    X = []
    for i, k in enumerate(nums):
        med = median(float(r[k]) for r in train if r[k] != "")
        if any(r[k] == "" for r in allrows):
            check(fit["medians"][k], med)
        vals = np.array([float(r[k]) if r[k] != "" else med for r in allrows])
        z = vals[: len(train)]
        mu = np.dot(w, z) / w.sum()
        sd = np.sqrt(np.dot(w, (z - mu) ** 2) / w.sum()) if np.ptp(z) else 1
        check(fit["mean"][i], mu)
        check(fit["scale"][i], sd)
        X.append((vals - mu) / sd)
    for label in cat:
        k, v = label.split("=")
        X.append([int(r[k] == v) for r in allrows])
    if imputed:
        X.append([int(r["missing"]) for r in allrows])
    X = np.array(X).T
    coef = np.array(fit["coef"])
    p = 1 / (1 + np.exp(-(X @ coef + fit["intercept"])))
    n = len(train)
    check(p[n:], [prob[r["cell"]][MODELS.index(model)] for r in test])
    # Check stationarity for unpenalized intercept and C=1 weighted logistic loss.
    residual = w * (p[:n] - [int(r["failures"]) / int(r["targets"]) for r in train])
    gradient = np.r_[residual.sum(), X[:n].T @ residual + coef] / w.sum()
    assert np.max(abs(gradient)) < 1e-6
    return float(np.max(abs(gradient)))


def check_c(data):
    fits = json.loads((D / "fits.json").read_text())
    pred, mem = defaultdict(dict), defaultdict(dict)
    for r in read(D / "predictions.csv"):
        group = pred[r["analysis"]]
        key = r["cell"], r["repeat"]
        assert key not in group
        group[key] = r
    for r in read(D / "membership.csv"):
        mem[r["analysis"]][r["cell"]] = r["included"] == "1"
    bs, delta = read(D / "brier.csv"), read(D / "contrasts.csv")
    losses = {(r["analysis"], r["task"]): r for r in read(D / "task_losses.csv")}
    assert len(bs) == 48 and len(delta) == 72 and len(fits) == len(pred) == 12
    maxgrad = 0
    for pop, support, mode in itertools.product(
        ["generated", "all"], ["complete", "imputed"], data
    ):
        name = f"{pop}_{support}_{mode}"
        G = defaultdict(list)
        rows, prob = [], {}
        for c, (x, t) in data[mode].items():
            keep = (
                (pop == "all" or x["route"] != "template_rule")
                and (support == "imputed" or x["pse"] != "")
                and (mode != "no_table" or not x["task"].startswith("read-table"))
            )
            assert keep == mem[name][c]
            if not keep:
                continue
            rows.append(x)
            errors = []
            for r in t:
                q = pred[name].pop((c, r["repeat"]))
                assert q["task"] == x["task"] and q["fold"] == x["fold"]
                assert int(q["unknown"]) == (r["success"] == "") and int(q["y"]) == (
                    r["success"] != "1"
                )
                p = np.array([float(q[k]) for k in MODELS])
                assert all(0 <= v <= 1 for v in p)
                check(prob.setdefault(c, p), p)
                errors.append((p - int(q["y"])) ** 2)
            G[x["task"]].append(np.average(errors, axis=0))
        assert not pred[name]
        for fold in "12345":
            train = [r for r in rows if r["fold"] != fold]
            test = [r for r in rows if r["fold"] == fold]
            for m in MODELS:
                maxgrad = max(
                    maxgrad,
                    check_fit(
                        fits[name][fold + "/" + m],
                        train,
                        test,
                        m,
                        support == "imputed",
                        prob,
                    ),
                )
        a = np.array([np.average(G[u], axis=0) for u in sorted(G)])
        for u, v in zip(sorted(G), a):
            check([losses[name, u][m] for m in MODELS], v)
        boot = resample(a)
        for r in bs:
            if r["analysis"] == name:
                j = MODELS.index(r["model"])
                assert int(r["tasks"]) == len(G) and int(r["cells"]) == len(rows)
                for k in ("targets", "failures", "missing", "unknown"):
                    assert int(r[k]) == sum(
                        int(x["target_unknown" if k == "unknown" else k]) for x in rows
                    )
                check(
                    [r["bs"], r["lo"], r["hi"]],
                    [a[:, j].mean(), *np.percentile(boot[:, j], [2.5, 97.5])],
                )
        for r in delta:
            if r["analysis"] == name:
                i, j = MODELS.index(r["ref"]), MODELS.index(r["candidate"])
                check(
                    [r["delta"], r["lo"], r["hi"]],
                    [
                        (a[:, i] - a[:, j]).mean(),
                        *np.percentile(boot[:, i] - boot[:, j], [2.5, 97.5]),
                    ],
                )
    print(
        "C OK: strict time, folds, features, inclusion, 240 fits, OOF scores, 72 paired contrasts."
    )
    print("Maximum absolute normalized L2 gradient:", maxgrad)


def check_b():
    units = defaultdict(list)
    for r in read(HERE / "inputs/pairs.csv"):
        units[r["task"]].append(r)
    assert (
        len(units) == 60
        and sum(int(r["draft"]) for v in units.values() for r in v) == 1194
    )
    assert all(
        len(v) == 20 and len({r["repeat"] for r in v}) == 20 for v in units.values()
    )
    results = read(D / "replay.csv")
    assert len(results) == 534
    biggest = defaultdict(list)
    samples = {}
    for r in results:
        pop, m, s = r["population"], r["metric"], r["scenario"]
        drawkey = pop, r["omit_type"], r["omit"]
        taskdiff = []
        d = v = n = 0
        for u in sorted(units):
            if pop == "fallback" and units[u][0]["route"] != "model_fallback":
                continue
            if r["omit"] in (u, family(u)):
                continue
            changes = []
            for x in units[u]:
                a, b = x["direct_" + m], x["full_" + m]
                if m == "risk" and s == "observed" and "" in (a, b):
                    continue
                left = int(a == "1" or (not a and s == "lower"))
                right = int(b == "1" or (not b and s == "upper"))
                d += left
                v += right
                n += 1
                changes.append(right - left)
            taskdiff.append(100 * sum(changes) / len(changes))
        assert (int(r["direct"]), int(r["full"]), int(r["n"])) == (d, v, n)
        assert int(r["tasks"]) == len(taskdiff)
        if drawkey not in samples:
            samples[drawkey] = np.random.default_rng(7102).choice(
                len(taskdiff), (10000, len(taskdiff))
            )
        boot = np.array(taskdiff)[samples[drawkey]].mean(axis=1)
        check(
            [r["pooled_pp"], r["diff_pp"], r["lo"], r["hi"]],
            [100 * (v - d) / n, np.mean(taskdiff), *np.percentile(boot, [2.5, 97.5])],
        )
        if r["omit_type"] == "instance":
            biggest[pop, m, s].append((abs(float(r["change_pp"])), r["omit"]))
    peaks = {
        (r["population"], r["metric"], r["scenario"], r["omit"])
        for r in read(D / "max_influence.csv")
    }
    assert peaks == {
        (*k, u) for k, v in biggest.items() for z, u in v if abs(z - max(v)[0]) < 1e-12
    }
    assert len(samples) == 89
    print(
        "B OK: 1200 pairs, 89 subsets, 534 estimates and intervals, maximum influences."
    )


if __name__ == "__main__":
    frozen()
    for k, v in hashes(HERE / "INPUTS.sha256").items():
        assert sha((HERE / k).read_bytes()) == v
    check_c(check_time())
    check_b()
