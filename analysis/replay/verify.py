"""Recompute paper statistics from CSV records. Run with Python 3.11+ and NumPy."""

from collections import Counter
from statistics import fmean

import metrics as m
import numpy as np

if not __debug__:
    raise RuntimeError("Run without -O to enable the consistency checks.")


def status(row, arm):
    delivery = row[arm + "_delivered"]
    if not delivery:
        return "unknown"
    if delivery == "0":
        return "none"
    return {"0": "failure", "1": "success"}[row[arm + "_native_success"]]


def replay():
    rows = m.load("paired_validation")
    assert len(set((r["task"], r["repeat"]) for r in rows)) == len(rows) == 1200
    assert sum(int(r["draft"]) for r in rows) == 1194
    matrix = Counter((status(r, "full"), status(r, "direct")) for r in rows)
    cols = ["success", "failure", "none"]
    tab = [[matrix[a, b] for b in cols] for a in cols + ["unknown"]]
    assert tab == [[1087, 25, 0], [0, 51, 0], [0, 30, 3], [1, 0, 3]]
    print("Table 10 (direct columns: success, failure, no delivery)", tab)
    for arm, tot in [("full", 1193), ("direct", 1189)]:
        scores = [int(r[arm + "_risk"]) for r in rows if r[arm + "_risk"] != ""]
        assert len(scores) == tot
        print(arm, sum(scores), len(scores), round(fmean(scores) * 100, 2))
    for name, subset, target in [
        ("all", rows, [2.00, 0.08, 5.33]),
        (
            "fallback",
            [r for r in rows if r["route"] == "model_fallback"],
            [6.00, 0.50, 15.50],
        ),
    ]:
        grouped_runs = m.group(subset, lambda r: r["task"])
        assert all(len(v) == 20 for v in grouped_runs.values())
        native = np.array(
            [
                100
                * fmean(
                    int(r["full_native_success"] == "1")
                    - int(r["direct_native_success"] == "1")
                    for r in grouped_runs[k]
                )
                for k in sorted(grouped_runs)
            ]
        )
        rng = np.random.default_rng(7102)
        boot = native[rng.integers(0, len(native), size=(10000, len(native)))].mean(
            axis=1
        )
        stats = [float(native.mean()), *np.quantile(boot, [0.025, 0.975]).tolist()]
        assert np.allclose(stats, target, atol=0.005)
        print("Confirmed native success change (pp) and 95% CI", name, stats)
    pairs = [r for r in rows if r["direct_risk"] and r["full_risk"]]
    assert len(pairs) == 1188
    counts = Counter((r["direct_risk"], r["full_risk"]) for r in pairs)
    assert counts == {("0", "0"): 1087, ("1", "0"): 50, ("1", "1"): 51}
    outcomes = Counter(
        status(r, "full")
        for r in pairs
        if r["direct_risk"] == "1" and r["full_risk"] == "0"
    )
    assert outcomes == {"success": 24, "none": 26}
    print("Paired risk: 101/1188 to 51/1188. Avoided errors", outcomes)
    grouped = m.group(pairs, lambda r: r["task"])
    diffs = {
        i: fmean(int(x["full_risk"]) - int(x["direct_risk"]) for x in v)
        for i, v in grouped.items()
    }
    d = np.array([diffs[i] for i in sorted(diffs)])
    assert len(d) == 60 and (d < 0).sum() == 8 and (d == 0).sum() == 52
    # In these data all nonzero signed ranks are negative. Only two sign assignments
    # attain either extreme of the two-sided exact signed-rank distribution.
    p = 2 / 2 ** int(np.count_nonzero(d))
    rng = np.random.default_rng(7102)
    draws = d[rng.integers(0, len(d), size=(10000, len(d)))].mean(axis=1)
    ci = np.quantile(draws, [0.025, 0.975]) * 100
    print("Instance-weighted pp, percentile CI and exact p", d.mean() * 100, ci, p)
    assert np.allclose([d.mean() * 100, *ci], [-4.29, -8.77, -0.99], atol=0.005)
    for fam in ["click-checkboxes", "read-table", "search-engine", "use-spinner"]:
        print(
            fam,
            "within and leave-one-out pp",
            *[
                round(
                    100
                    * fmean(v for k, v in diffs.items() if k.startswith(fam) == flag),
                    2,
                )
                for flag in [True, False]
            ],
        )


def rule():
    dec = m.load("L4_decisions")
    assert len(dec) == 1728
    keys = {}
    for panel, name in [
        ("paired", "paired_validation"),
        ("extension", "extended_validation"),
    ]:
        for r in m.load(name):
            if not r["task"].startswith("read-table-2-"):
                continue
            keys[panel, r.get("model", "M1"), r["task"], r["repeat"]] = r
    seen = set()
    for r in dec:
        key = (r["panel"], r["model"], r["task"], r["repeat"])
        assert (*key, r["version"]) not in seen
        seen.add((*key, r["version"]))
        errors = Counter(filter(None, keys[key]["errors" + r["version"]].split("|")))
        flags = errors.pop("wrong_source", 0)
        assert flags == int(r["flags"]) == int(r["distinct_visible_values"])
        # Removing this diagnostic changes admission only if no other errors remain.
        change = bool(flags and not errors)
        assert change == bool(int(r["changed"]))
        assert r["without_wrong_source"] == ("accept" if change else r["observed"])
        if change:
            assert r["observed"] == "revise"
    for k, expected in [
        (("paired", "1"), (60, 6, 8, 5)),
        (("paired", "2"), (14, 3, 9, 3)),
        (("extension", "1"), (1599, 19, 32, 14)),
        (("extension", "2"), (55, 7, 15, 5)),
    ]:
        v = [r for r in dec if (r["panel"], r["version"]) == k]
        nums = (
            len(v),
            sum(int(x["flags"]) > 0 for x in v),
            sum(int(x["flags"]) for x in v),
            sum(int(x["changed"]) for x in v),
        )
        assert nums == expected
        print("Table 11", k, nums)
    for panel, expected in [("paired", (5, 1, 4)), ("extension", (14, 10, 4))]:
        cases = [
            r
            for r in m.load("L4_cases")
            if r["panel"] == panel and r["v1_only_source"] == "1"
        ]
        assert (
            len(cases),
            sum(int(r["success"]) for r in cases),
            sum(r["delivered"] == "0" for r in cases),
        ) == expected
        if panel == "paired":
            assert all(r["direct_error"] == "1" for r in cases)
        assert all(r["model"] == "M1" for r in cases)


def entropy_examples():
    s = m.load("PSE_summary")
    for mode, expected in [
        ("encodable", (1000, 56, 99)),
        ("successful", (976, 56, 99)),
    ]:
        sub = [r for r in s if r["mode"] == mode and r["panel"] in ("all30", "all36")]
        assert (
            tuple(
                sum(int(r[k]) for r in sub)
                for k in ["items", "split_roles", "merge_seq"]
            )
            == expected
        )
    rows = m.load("plan_features")
    oa = [
        r
        for r in rows
        if r["arm"] == "tgvp" and r["model"] == "M2" and r["family"] == "e1"
    ]
    assert len(oa) == 60 and all(r["success"] == "1" for r in oa)
    assert len(set((r["roles"], r["wires"]) for r in oa)) == 1
    assert Counter(r["control"] for r in oa) == {'[[2,3,"after"]]': 33, "[]": 27}
    vals = [
        m.H(r["graph"] for r in group)
        for group in m.group(oa, lambda r: r["task"]).values()
    ]
    assert len(vals) == 12 and round(fmean(vals), 3) == 0.888
    print("Message transfer mean PSE", fmean(vals))
    a, b = sorted(
        [
            r
            for r in rows
            if r["panel"] == "all30"
            and r["arm"] == "tgvp"
            and r["model"] == "M1"
            and r["task"] == "read-table-2-test-7000"
            and r["repeat"] in ("4", "20")
        ],
        key=lambda r: int(r["repeat"]),
    )
    assert (
        a["roles"] == b["roles"]
        and a["control"] == b["control"]
        and a["graph"] != b["graph"]
    )
    assert (
        a["wires"] != "[]"
        and b["wires"] == "[]"
        and a["success"] == b["success"] == "1"
    )
    print("Replay, admission and representation checks passed.")


if __name__ == "__main__":
    m.main()
    replay()
    rule()
    entropy_examples()
