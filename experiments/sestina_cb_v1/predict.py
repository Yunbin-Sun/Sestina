"""Frozen exploratory predictions. All selection and training are by task group."""

import itertools
import math
import warnings
from collections import Counter, defaultdict

import numpy as np
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression

from common import dump, read, sha, write

MODELS = {"base": [], "pse": ["pse"], "ase": ["ase"], "both": ["pse", "ase"]}
PAIRS = [
    ("ase", "both"),
    ("base", "pse"),
    ("base", "ase"),
    ("base", "both"),
    ("pse", "both"),
    ("ase", "pse"),
]
CATS = ["route", "family", "model", "panel", "budget"]
NUM = ["success_rate", "delivery_rate", "encodable", "history"]


def entropy(values):
    if len(values) < 2:
        return None
    return math.fsum(
        -n / len(values) * math.log2(n / len(values)) for n in Counter(values).values()
    )


def split(rows, out):
    groups = defaultdict(list)
    fam = {}
    for row in rows:
        u = row["task"]
        assert fam.setdefault(u, row["family"]) == row["family"]
        cell = "|".join(row[k] for k in ["panel", "model", "arm", "task"])
        groups[cell].append(row)
    order = sorted(fam, key=lambda u: (fam[u], sha(("7102|" + u).encode())))
    fold = {u: i % 5 + 1 for i, u in enumerate(order)}
    assert len(groups) == 616 and len(order) == 76
    write(
        out / "folds.csv",
        [{"task": u, "family": fam[u], "fold": fold[u]} for u in order],
    )
    audit, features = [], []
    for cell, group in sorted(groups.items()):
        seq = sorted(group, key=lambda r: (int(r["start_ns"]), int(r["repeat"])))
        assert sorted(int(r["repeat"]) for r in seq) == list(range(1, 21))
        assert all(len({r[k] for r in seq}) == 1 for k in CATS + ["screen"])
        cut = int(seq[10]["start_ns"])
        past, future = [], []
        for i, r in enumerate(seq, 1):
            assert int(r["start_ns"]) < int(r["end_ns"])
            if i > 10:
                phase = "target"
                future.append(r)
            elif int(r["end_ns"]) < cut:
                phase = "history"
                past.append(r)
            else:
                phase = "overlap"
            audit.append(
                {
                    "cell": cell,
                    "repeat": r["repeat"],
                    "rank": i,
                    "start_ns": r["start_ns"],
                    "end_ns": r["end_ns"],
                    "cut_ns": cut,
                    "phase": phase,
                    "fold": fold[r["task"]],
                }
            )
        for mode in ["scheduled", "known", "no_table"]:
            h = [r for r in past if mode != "known" or r["success"] != ""]
            t = [r for r in future if mode != "known" or r["success"] != ""]
            x = dict(
                mode=mode,
                cell=cell,
                fold=fold[seq[0]["task"]],
                cut_ns=cut,
                **{k: seq[0][k] for k in CATS + ["arm", "task"]},
            )
            plans = [r for r in h if r["graph"]]
            assert all(bool(r["actions"]) == bool(r["graph"]) for r in h)
            x.update(
                history=len(h),
                overlap=10 - len(past),
                history_unknown=sum(r["success"] == "" for r in h),
                success_rate=sum(r["success"] == "1" for r in h) / len(h)
                if h
                else None,
                delivery_rate=sum(int(r["delivered"]) for r in h) / len(h)
                if h
                else None,
                encodable=len(plans),
                missing=int(len(plans) < 2),
                pse=entropy([r["graph"] for r in plans]),
                ase=entropy([r["actions"] for r in plans]),
                targets=len(t),
                target_unknown=sum(r["success"] == "" for r in t),
                failures=sum(r["success"] != "1" for r in t),
            )
            features.append((x, t))
    write(out / "split.csv", audit)
    write(out / "features.csv", [x for x, t in features])
    return features


def design(train, test, extras, imputed, w):
    keys = NUM + extras
    values = np.array([[x[k] for k in keys] for x in train + test], dtype=float)
    n = len(train)
    fill = {}
    for j, key in enumerate(keys):
        missing = np.isnan(values[:, j])
        if missing.any():
            assert imputed and key in extras
            available = values[:n, j][~missing[:n]]
            if not len(available):
                raise ValueError("no estimable training entropy")
            fill[key] = float(np.median(available))
            values[missing, j] = fill[key]
    mu = np.average(values[:n], axis=0, weights=w)
    sd = np.sqrt(np.average((values[:n] - mu) ** 2, axis=0, weights=w))
    sd[np.ptp(values[:n], axis=0) == 0] = 1.0
    cols = [(values - mu) / sd]
    names = list(keys)
    for key in CATS:
        for category in sorted({x[key] for x in train}):
            cols.append(np.array([[int(x[key] == category)] for x in train + test]))
            names.append(key + "=" + category)
    if imputed:
        names.append("missing")
        cols.append(np.array([[x["missing"]] for x in train + test]))
    mat = np.hstack(cols)
    return (
        mat[:n],
        mat[n:],
        {"columns": names, "medians": fill, "mean": mu.tolist(), "scale": sd.tolist()},
    )


def fit(train, test, imputed, extras):
    counts = Counter(x["task"] for x in train)
    assert not set(counts).intersection(x["task"] for x in test)
    w = np.array([len(train) / len(counts) / counts[x["task"]] for x in train])
    X, Z, info = design(train, test, extras, imputed, w)
    # Two binomial counts per unit give the same objective as expanding the targets.
    y = np.tile([0, 1], len(train))
    f = np.array([x["failures"] / x["targets"] for x in train])
    weights = np.column_stack((w * (1 - f), w * f)).ravel()
    used = weights > 0
    if len(np.unique(y[used])) != 2:
        raise ValueError("single-class training fold")
    lr = LogisticRegression(
        C=1.0,
        l1_ratio=0.0,
        solver="lbfgs",
        fit_intercept=True,
        tol=1e-10,
        max_iter=5000,
        class_weight=None,
    )
    with warnings.catch_warnings():
        warnings.simplefilter("error", ConvergenceWarning)
        lr.fit(np.repeat(X, 2, axis=0)[used], y[used], sample_weight=weights[used])
    info.update(
        coef=lr.coef_[0].tolist(),
        intercept=float(lr.intercept_[0]),
        iterations=int(lr.n_iter_[0]),
        train_cells=len(train),
        train_tasks=len(counts),
        test_cells=len(test),
    )
    return lr.predict_proba(Z)[:, 1], info


def analyze(inputs, out):
    features = split(read(inputs / "runs.csv"), out)
    preds, membership, losses, summary, contrasts, fits = [], [], [], [], [], {}
    for pop, support, mode in itertools.product(
        ["generated", "all"],
        ["complete", "imputed"],
        ["scheduled", "known", "no_table"],
    ):
        name = f"{pop}_{support}_{mode}"
        chosen, targets = [], {}
        for x, t in features:
            if x["mode"] != mode:
                continue
            reasons = []
            if pop == "generated" and x["route"] == "template_rule":
                reasons.append("template")
            if mode == "no_table" and x["family"] == "read-table-2":
                reasons.append("family")
            if support == "complete" and x["missing"]:
                reasons.append("missing")
            if not x["history"] or not t:
                reasons.append("empty")
            membership.append(
                {
                    "analysis": name,
                    "cell": x["cell"],
                    "included": int(not reasons),
                    "excluded_for": "|".join(reasons),
                }
            )
            if not reasons:
                chosen.append(x)
                targets[x["cell"]] = t
        grouped = defaultdict(list)
        fits[name] = {}
        for fold in range(1, 6):
            train = [x for x in chosen if x["fold"] != fold]
            test = [x for x in chosen if x["fold"] == fold]
            scores = {}
            for model, extras in MODELS.items():
                scores[model], fits[name][str(fold) + "/" + model] = fit(
                    train, test, support == "imputed", extras
                )
            for i, x in enumerate(test):
                p = np.array([scores[k][i] for k in MODELS])
                y = []
                for r in targets[x["cell"]]:
                    y.append(int(r["success"] != "1"))
                    preds.append(
                        dict(
                            analysis=name,
                            fold=fold,
                            task=x["task"],
                            cell=x["cell"],
                            repeat=r["repeat"],
                            unknown=int(r["success"] == ""),
                            y=y[-1],
                            **dict(zip(MODELS, p)),
                        )
                    )
                grouped[x["task"]].append(
                    ((np.array(y)[:, None] - p) ** 2).mean(axis=0)
                )
        tasks = sorted(grouped)
        a = np.stack([np.mean(grouped[u], axis=0) for u in tasks])
        for u, row in zip(tasks, a):
            losses.append(
                dict(
                    analysis=name,
                    task=u,
                    cells=len(grouped[u]),
                    **dict(zip(MODELS, row)),
                )
            )
        draws = np.random.default_rng(7102).integers(
            0, len(tasks), size=(10000, len(tasks))
        )
        boot = a[draws].mean(axis=1)
        point = a.mean(axis=0)
        meta = {
            "analysis": name,
            "tasks": len(tasks),
            "cells": len(chosen),
            "missing": sum(x["missing"] for x in chosen),
            "targets": sum(x["targets"] for x in chosen),
            "unknown": sum(x["target_unknown"] for x in chosen),
            "failures": sum(x["failures"] for x in chosen),
            "tasks_with_failures": len({x["task"] for x in chosen if x["failures"]}),
        }
        for j, k in enumerate(MODELS):
            lo, hi = np.quantile(boot[:, j], [0.025, 0.975])
            summary.append(dict(**meta, model=k, bs=point[j], lo=lo, hi=hi))
        for ref, alt in PAIRS:
            i, j = list(MODELS).index(ref), list(MODELS).index(alt)
            lo, hi = np.quantile(boot[:, i] - boot[:, j], [0.025, 0.975])
            contrasts.append(
                {
                    "analysis": name,
                    "ref": ref,
                    "candidate": alt,
                    "delta": point[i] - point[j],
                    "lo": lo,
                    "hi": hi,
                }
            )
    write(out / "membership.csv", membership)
    write(out / "predictions.csv", preds)
    write(out / "task_losses.csv", losses)
    write(out / "brier.csv", summary)
    write(out / "contrasts.csv", contrasts)
    dump(out / "fits.json", fits)
    print("C:", len(preds), "target records across 12 overlapping analyses")
