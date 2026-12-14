"""Reproduce the offline L4 and PSE summaries from de-identified features. Python 3.11+."""

import csv
import json
from collections import Counter, defaultdict
from itertools import combinations
from math import log2
from pathlib import Path
from statistics import fmean

O = Path(__file__).resolve().parent


def load(n):
    path = O / (n + ".csv")
    if n == "contrasts" and not path.exists():
        path = O.parent / "contrasts.csv"
    with path.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def save(n, rows):
    with (O / (n + ".csv")).open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def group(rows, key):
    d = defaultdict(list)
    for r in rows:
        d[key(r)].append(r)
    return d


def H(values):
    c = Counter(values)
    n = c.total()
    return sum(-m / n * log2(m / n) for m in c.values())


def l4():
    main = load("paired_validation")
    ext = [
        r
        for r in load("extended_validation")
        if r["env"] == "miniwob" and r["route"] == "fallback"
    ]
    assert (len(main), len(ext)) == (1200, 4000)
    cases = []
    for which, rows in [("paired", main), ("extension", ext)]:
        for r in rows:
            a, b = [set(r[k].split("|")) - {""} for k in ("errors1", "errors2")]
            if "wrong_source" not in (a | b):
                continue
            cases.append(
                dict(
                    panel=which,
                    model=r.get("model", "M1"),
                    task=r["task"],
                    repeat=r["repeat"],
                    v1=r["errors1"],
                    v2=r["errors2"],
                    v1_only_source=int(a == {"wrong_source"}),
                    v2_only_source=int(b == {"wrong_source"}),
                    direct_error=r.get("direct_risk", ""),
                    delivered=r.get("delivered", r.get("full_delivered")),
                    success=r.get("success", r.get("full_native_success")),
                    final_error=r.get("full_risk", ""),
                )
            )
        one = [r for r in cases if r["panel"] == which]
        print(which, "unique", len(one))
        for k in ["v1", "v2"]:
            for sole in [False, True]:
                sub = [
                    r
                    for r in one
                    if "wrong_source" in r[k].split("|")
                    and (not sole or r[k + "_only_source"])
                ]
                print(
                    k,
                    "only" if sole else "any",
                    len(sub),
                    sum(r[k].split("|").count("wrong_source") for r in sub),
                    Counter((r["delivered"], r["success"]) for r in sub),
                    Counter(r["task"] for r in sub),
                )
    save("L4_cases", cases)


def calc(rows):
    keys = ["seq", "bag", "roles", "rolebag", "graph"]
    d = {k: H(r[k] for r in rows) for k in keys}
    for k in keys[:-1]:
        joint = H((r["graph"], r[k]) for r in rows)
        d["PSE_given_" + k] = max(0, joint - d[k])
        d[k + "_given_PSE"] = max(0, joint - d["graph"])
    assert d["rolebag_given_PSE"] < 1e-9
    return d


def main():
    l4()
    rows = load("plan_features")
    rows = [r for r in rows if r["panel"] != "search_only"]
    for r in rows:
        if r["graph"]:
            roles = json.loads(r["roles"])
            r.update(
                seq=tuple(x[0] for x in roles),
                bag=tuple(sorted(x[0] for x in roles)),
                rolebag=tuple(sorted(map(tuple, roles))),
            )
    rows += [dict(r, panel="all36") for r in rows if r["panel"] == "original"]
    ref = {
        (r["panel"], r["model"]): r
        for r in load("contrasts")
        if r["metric"] == "conditional"
    }
    items = []
    summary = []
    witness = []
    for (panel, m), subset in group(rows, lambda r: (r["panel"], r["model"])).items():
        assert (panel, m) in ref
        for mode in ["encodable", "effective", "successful"]:
            sub = []
            for task, grp in group(subset, lambda r: r["task"]).items():
                arms = group(grp, lambda r: r["arm"])
                k = 5 if panel in ["all36", "original"] else 20
                assert all(
                    sorted(int(r["repeat"]) for r in v) == list(range(1, k + 1))
                    for v in arms.values()
                )
                pool = {
                    arm: [
                        r
                        for r in v
                        if r["graph"]
                        and (
                            mode == "encodable"
                            or (
                                r["effective"] == "1"
                                and (mode != "successful" or r["success"] == "1")
                            )
                        )
                    ]
                    for arm, v in arms.items()
                }
                assert len(pool) == 2
                if min(map(len, pool.values())) < 2:
                    continue
                for arm, v in pool.items():
                    base = dict(
                        panel=panel,
                        model=m,
                        arm=arm,
                        task=task,
                        family=v[0]["family"],
                        mode=mode,
                    )
                    out = calc(v)
                    pairs = Counter()
                    for a, b in combinations(v, 2):
                        if a["graph"] == b["graph"]:
                            if a["seq"] != b["seq"]:
                                pairs["merge_seq"] += 1
                            continue
                        for key in ["bag", "seq", "rolebag", "roles"]:
                            if a[key] == b[key]:
                                pairs["split_" + key] += 1
                        if a["roles"] == b["roles"] and a["wires"] != b["wires"]:
                            pairs["different_wires"] += 1
                            if a["control"] == b["control"]:
                                pairs["same_controls"] += 1
                        if mode == "encodable" and a["rolebag"] == b["rolebag"]:
                            witness.append(
                                dict(
                                    **base,
                                    rep1=a["repeat"],
                                    rep2=b["repeat"],
                                    success1=a["success"],
                                    success2=b["success"],
                                    same_order=int(a["roles"] == b["roles"]),
                                    same_control=int(a["control"] == b["control"]),
                                    different_wires=int(a["wires"] != b["wires"]),
                                    roles1=a["roles"],
                                    roles2=b["roles"],
                                    wires1=a["wires"],
                                    wires2=b["wires"],
                                    control1=a["control"],
                                    control2=b["control"],
                                )
                            )
                    sub.append(
                        dict(
                            **base,
                            n=len(v),
                            **out,
                            **{
                                key: pairs[key]
                                for key in [
                                    "merge_seq",
                                    "split_bag",
                                    "split_seq",
                                    "split_rolebag",
                                    "split_roles",
                                    "different_wires",
                                    "same_controls",
                                ]
                            },
                        )
                    )
            items.extend(sub)
            for arm, ar in group(sub, lambda r: r["arm"]).items():
                strata = group(
                    ar,
                    lambda r: r["family"] if panel in ["original", "all36"] else "all",
                )
                means = {
                    key: fmean(fmean(row[key] for row in v) for v in strata.values())
                    for key in out
                }
                if mode == "encodable":
                    q = ref[panel, m]
                    target = float(q["left_mean" if arm == "tgvp" else "right_mean"])
                    assert (
                        len(ar) == int(q["n_pairs"])
                        and abs(means["graph"] - target) < 1e-10
                    ), (panel, m, arm, len(ar), means["graph"], q)
                counts = {
                    key: sum(row[key] > 0 for row in ar)
                    for key in [
                        "merge_seq",
                        "split_bag",
                        "split_seq",
                        "split_rolebag",
                        "split_roles",
                        "different_wires",
                        "same_controls",
                    ]
                }
                summary.append(
                    dict(
                        panel=panel,
                        model=m,
                        arm=arm,
                        mode=mode,
                        items=len(ar),
                        plans=sum(row["n"] for row in ar),
                        **means,
                        **counts,
                    )
                )
    assert sum(r["mode"] == "encodable" for r in summary) == 38
    print("All 38 paired conditional PSE arm means matched.")
    save("PSE_items", items)
    save("PSE_summary", summary)
    if witness:
        save("PSE_examples", witness)
    for mode in ("encodable", "effective", "successful"):
        for panel in ["main", "replication", "original", "all30", "all36"]:
            sub = [r for r in summary if r["mode"] == mode and r["panel"] == panel]
            print(
                mode,
                panel,
                *(
                    sum(r[k] for r in sub)
                    for k in (
                        "items",
                        "plans",
                        "merge_seq",
                        "split_bag",
                        "split_seq",
                        "split_rolebag",
                        "split_roles",
                        "different_wires",
                        "same_controls",
                    )
                ),
            )


if __name__ == "__main__":
    main()
