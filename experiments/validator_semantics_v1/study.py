"""Reconstruct all pairs and derive coverage, confusion counts and decision matrices."""

import offline
import csv, json, sys, subprocess
from itertools import combinations
from collections import Counter, defaultdict
from pathlib import Path
import arms, cases
from cases import D, ROOT, canon, digest
from test_controls import check


def write(p, rows):
    with p.open("x", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        for r in rows:
            assert r.keys() == rows[0].keys()
            w.writerow(
                {
                    k: canon(v) if isinstance(v, (dict, list)) else v
                    for k, v in r.items()
                }
            )


def evaluate(c):
    raw = c["raw"]
    a = (
        arms.run(raw, c["pg"], c["route"], c["mode"])
        if raw
        else dict(stage="no_draft", v0="NA", v1="NA", v2="NA")
    )
    expected = c["expected"]
    if expected:
        assert a.get("issues", []) == expected["issues"], c["uid"]
        if a["stage"] == "adaptation_failed":
            assert a["reason"] == expected["decision"]
        else:
            assert a["v0"] == expected["decision"], c["uid"]
    r = {k: v for k, v in c.items() if k not in ("raw", "pg", "expected")}
    r.update(
        role="development"
        if c["group"] in ("local", "sentence", "prefix")
        else "retrospective",
        raw_sha=digest(raw) if raw else "",
        fingerprint=cases.hist.parse(raw)[1] if raw else "",
        screen=digest(c["pg"]),
        v0_reconciled=int(bool(expected)),
        stage=a["stage"],
        adapt_error=a.get("reason", ""),
        common=a.get("common", []),
        sinks=a.get("sinks", []),
        refs0=a.get("refs0", []),
        refs12=a.get("refs12", []),
        bindings=a.get("checks", {}),
    )
    for i in range(3):
        d = a.get("codes" + str(i), {})
        r[f"v{i}"] = a[f"v{i}"]
        r[f"codes{i}"] = d
        assert set(d.get("wrong_source", [])) <= set(r["sinks"])
        if a["stage"] != "target":
            assert not d
    return r


def rate(num, n):
    return round(num / n, 8) if n else "NA"


def summary(name, rs, i):
    ver = f"v{i}"
    codes = f"codes{i}"
    raw = [r for r in rs if r["stage"] != "no_draft"]
    n = len(raw)
    stages = Counter(r["stage"] for r in rs)
    targets = [r for r in raw if r["stage"] == "target"]
    entered = len(targets) + stages["no_target"]
    edge_key = "refs0" if not i else "refs12"
    ref = [r for r in targets if r[edge_key]]

    def ws(r):
        return set(r[codes].get("wrong_source", []))

    def positive(r):
        return bool(r["wrong"]) and set(r["wrong"]) <= ws(r)

    def count(g, t):
        return sum(r["truth"] == t for r in g)

    aa, ww, uu = (count(raw, t) for t in ("aligned", "wrong", "unknown"))
    a, w, u = (count(targets, t) for t in ("aligned", "wrong", "unknown"))
    assert aa + ww + uu == n and a + w + u == len(targets)
    fp = sum(r["truth"] == "aligned" and bool(ws(r)) for r in targets)
    tp = sum(positive(r) for r in targets)
    unknown_alarm = sum(r["truth"] == "unknown" and bool(ws(r)) for r in targets)
    fields = sum(len(r["wrong"]) for r in raw)
    reached = sum(len(set(r["wrong"]) & set(r["sinks"])) for r in raw)
    hit = sum(len(set(r["wrong"]) & ws(r)) for r in raw)
    decisions = Counter(r[ver] for r in rs)
    result = dict(
        cohort=name,
        version=ver,
        positions=len(rs),
        drafts=n,
        no_draft=stages["no_draft"],
        tasks=len({r["task"] for r in raw}),
        unique_raw=len({r["raw_sha"] for r in raw}),
        unique_json=len({r["fingerprint"] for r in raw}),
        base_plans=len({r["origin"] for r in raw if r["origin"]}),
        adaptation_failed=stages["adaptation_failed"],
        early_block=stages["early_block"],
        no_intent=stages["no_intent"],
        entered=entered,
        coverage=rate(entered, n),
        no_target=stages["no_target"],
        checked=len(targets),
        checked_rate=rate(len(targets), n),
        ref_examined=len(ref),
        ref_rate=rate(len(ref), n),
        aligned=aa,
        wrong=ww,
        unknown=uu,
        unknown_rate=rate(uu, n),
        aligned_checked=a,
        wrong_checked=w,
        unknown_checked=u,
        unknown_checked_rate=rate(u, len(targets)),
        aligned_unchecked=aa - a,
        wrong_unchecked=ww - w,
        unknown_unchecked=uu - u,
        fp=fp,
        fpr_checked=rate(fp, a),
        fpr_all=rate(fp, aa),
        tp=tp,
        tpr_checked=rate(tp, w),
        tpr_all=rate(tp, ww),
        unknown_alarm=unknown_alarm,
        wrong_fields=fields,
        checked_wrong_fields=reached,
        matched_fields=hit,
        field_tpr_checked=rate(hit, reached),
        field_tpr_all=rate(hit, fields),
    )
    for code in ["wrong_source", "value_transformation", "untraceable_source"]:
        result[code] = sum(bool(r[codes].get(code)) for r in raw)
        result[code + "_fields"] = sum(len(r[codes].get(code, [])) for r in raw)
    result.update(
        accepted=sum(r[ver].startswith("accept") for r in raw),
        revise=decisions["revise"],
        reject=decisions["reject"],
        no_decision=decisions["NA"],
        changed_from_v0=sum(r[ver] != r["v0"] for r in raw),
        diagnosis_changed=sum(r[codes] != r["codes0"] for r in raw),
    )
    assert (
        entered
        + sum(stages[k] for k in ["adaptation_failed", "early_block", "no_intent"])
        == n
    )
    return result


def groups(rows):
    direct = defaultdict(list)
    for r in rows:
        key = r["group"]
        direct[key].append(r)
        if key.startswith("B"):
            direct["B"].append(r)
        if key == "table":
            if r["truth"] == "wrong":
                direct["natural_wrong"].append(r)
                if r["panel"] != "other_attempt":
                    direct["formal_wrong"].append(r)
            if r["panel"] != "other_attempt":
                direct["formal_table"].append(r)
    return direct


def stats(rows, out):
    metrics = []
    details = []
    changes = []
    stages = []
    for name, g in sorted(groups(rows).items()):
        for i in range(3):
            metrics.append(summary(name, g, i))
        for key in ["family", "panel", "method", "model", "route"]:
            for sub in sorted({r[key] for r in g if r[key]}):
                subset = [r for r in g if r[key] == sub]
                if len(subset) == len(g):
                    continue
                for i in range(3):
                    details.append(dict(by=key, level=sub, **summary(name, subset, i)))
        for j, k in combinations(range(3), 2):
            before, after = f"v{j}", f"v{k}"
            matrix = Counter(
                (
                    r["truth"],
                    r["stage"],
                    r[before],
                    r[after],
                    r[f"codes{j}"] != r[f"codes{k}"],
                )
                for r in g
            )
            for (t, s, a, b, c), n in sorted(matrix.items()):
                changes.append(
                    dict(
                        cohort=name,
                        pair=before + "-" + after,
                        truth=t,
                        stage=s,
                        before=a,
                        after=b,
                        diagnostic_changed=int(c),
                        n=n,
                    )
                )
        for (s, t), n in sorted(Counter((r["stage"], r["truth"]) for r in g).items()):
            stages.append(dict(cohort=name, stage=s, truth=t, n=n))
    for name, data in [
        ("metrics", metrics),
        ("slices", details),
        ("transitions", changes),
        ("stages", stages),
    ]:
        write(out / (name + ".csv"), data)


def run(out, model=None):
    assert Path.cwd() == ROOT and __debug__ and sys.dont_write_bytecode
    out.mkdir()
    subprocess.run(
        [sys.executable, "-B", str(D / "holdout.py"), str(out)]
        + ([model] if model else []),
        check=True,
    )
    rows = [evaluate(r) for r in cases.all_cases()]
    counts = Counter(r["group"] for r in rows)
    assert counts == dict(
        local=60,
        sentence=60,
        prefix=89,
        S=504,
        B1=2402,
        B2=1063,
        B3=2402,
        B4=2402,
        table=2020,
        other_wrong=11,
    )
    assert len({(r["uid"], r["group"]) for r in rows}) == len(rows)
    g = groups(rows)
    assert (
        len(g["natural_wrong"]) == 57
        and sum(len(r["wrong"]) for r in g["natural_wrong"]) == 94
    )
    assert len(g["formal_wrong"]) == 52
    assert {r["uid"] for r in g["S"]} <= {r["uid"] for r in g["B"]}
    dev = {r["fingerprint"] for r in rows if r["role"] == "development"}
    assert not dev.intersection(
        r["fingerprint"] for r in rows if r["role"] == "retrospective"
    )
    write(out / "paired.csv", rows)
    stats(rows, out)
    write(out / "controls.csv", check())
    print(
        len(rows),
        "rows including sensitivity and no-draft; frozen checks",
        sum(r["v0_reconciled"] for r in rows),
    )
    print(arms.run.cache_info())


if __name__ == "__main__":
    run(Path(sys.argv[1]), *sys.argv[2:])
