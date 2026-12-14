"""Post hoc support checks, no fitting or new cutoffs."""

from pathlib import Path
from collections import defaultdict
from fractions import Fraction
import sys, json
from review import V, E, read, load, write, interval


def main(verified, out):
    out.mkdir()
    original = load(E / "E2b_screens.json")
    hist = defaultdict(list)
    for r in read(E / "E2b_features.csv"):
        if r["candidate"]:
            hist[r["instance"]].append(
                (r["candidate"], float(r["S"]), float(r["C"]), float(r["R"]))
            )
    new = defaultdict(list)
    for r in read(V / "scores/features.csv"):
        new[r["seed"]].append(
            (r["id"], *map(lambda k: float(Fraction(r[k])), ("S", "C", "R")))
        )
    history = {tuple(sorted(hist[k])) for k in original}
    seen = {r["seed"]: r["seen_feature"] == "1" for r in read(verified / "leakage.csv")}
    for k, v in seen.items():
        assert (tuple(sorted(new[k])) in history) == v
    rows = read(V / "scores/predictions.csv")
    result = []
    margins = []
    for rule in ("Slot-only", "original", "optimized"):
        rr = [r for r in rows if r["rule"] == rule]
        for task in sorted({r["task"] for r in rr}):
            scores = [float(r["score"]) for r in rr if r["task"] == task and r["score"]]
            tau = 0.8 if rule == "optimized" else 0.7
            margins.append(
                dict(
                    rule=rule,
                    task=task,
                    scored=len(scores),
                    threshold=tau,
                    minimum=min(scores, default=""),
                    maximum=max(scores, default=""),
                    nearest_distance=min((abs(a - tau) for a in scores), default=""),
                )
            )
        for name in (
            "as_sampled",
            "equal_negative_strata",
            "one_per_profile",
            "unseen_profiles_only",
        ):
            g = defaultdict(list)
            used = set()
            for r in rr:
                s = r["seed"]
                profile = tuple(sorted(new[s]))
                if name == "one_per_profile" and profile in used:
                    continue
                if name == "unseen_profiles_only" and seen[s]:
                    continue
                used.add(profile)
                g[r["task"]].append(r["gold"] == r["admitted"])
            n = sum(map(len, g.values()))
            pos = g["click-checkboxes-large"]
            neg = [a for k, a in g.items() if k != "click-checkboxes-large"]
            match = sum(pos) / len(pos)
            reject = (
                sum(sum(a) / len(a) for a in neg) / len(neg)
                if name == "equal_negative_strata"
                else sum(map(sum, neg)) / sum(map(len, neg))
            )
            result.append(
                dict(
                    rule=rule,
                    scope=name,
                    n=n,
                    covered=len(pos),
                    fallback=n - len(pos),
                    match=match,
                    reject=reject,
                    BA=(match + reject) / 2,
                )
            )
    write(out / "support.csv", result)
    write(out / "margins.csv", margins)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
