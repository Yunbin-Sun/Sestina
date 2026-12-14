"""Replay cached holdout pages without resetting a browser. Arbitrary-precision ranking."""

import offline
import csv, json, os, sys, tempfile
from collections import defaultdict
from fractions import Fraction as F
from pathlib import Path

D = Path(__file__).resolve().parent
H = D.parent / "sestina_holdout_audit_v1"
sys.path[:0] = [str(H), str(D.parents[1] / "src")]
os.environ.update(
    HF_HUB_OFFLINE="1",
    TRANSFORMERS_OFFLINE="1",
    TOKENIZERS_PARALLELISM="false",
    HF_HUB_DISABLE_TELEMETRY="1",
)
import score


def rows(n):
    return list(csv.DictReader((H / "scores" / n).open()))


def replay(out, model=None):
    if model:
        with tempfile.TemporaryDirectory(dir=out) as work:
            scores = Path(work) / "scores"
            score.run(H / "sample", scores, model)
            for name in ("features.csv", "predictions.csv", "metrics.csv"):
                assert (scores / name).read_bytes() == (
                    H / "scores" / name
                ).read_bytes(), name
    pages = {
        (p["task"], str(p["seed"])): p
        for p in json.loads((H / "sample/pages.json").read_bytes())
    }
    feats = defaultdict(list)
    for r in rows("features.csv"):
        feats[r["task"], r["seed"]].append(r)
    trace = []
    summaries = []
    for (t, s), page in pages.items():
        if not t.startswith("click-checkboxes"):
            continue
        p = page["page"]
        view = score.PageView(
            0, p["instruction"], tuple(score.Control(**c) for c in p["controls"])
        )
        ctx = score.understand_task(view)
        assert score.screen_sha256(score.catalog_screen(t, view)) == page["sha256"]
        pool = feats[t, s]
        gold = score.GOLD.get(t, "")
        assert (bool(gold), len(pool), ctx.intent) == (
            (True, 3, "select_checkboxes") if t.endswith("large") else (False, 0, None)
        )
        for rule, (w, a, tau) in score.RULES.items():
            ranking = []
            for z in pool:
                assert z["intent"] == ctx.intent and z["gold"] == gold
                base = (w * F(z["S"]) + (10 - w) * F(z["C"])) / 10
                total = (
                    base if z["R"] == "None" else ((10 - a) * base + a * F(z["R"])) / 10
                )
                ranking.append((total, z["id"], base, z))
            ranking.sort(key=lambda x: (-x[0], x[1]))
            top = ranking[0][1] if pool else ""
            value = ranking[0][0] if pool else None
            admit = top if pool and value >= F(tau, 100) else ""
            tie = int(bool(pool) and value == ranking[1][0])
            (pred,) = [
                r
                for r in rows("predictions.csv")
                if (r["task"], r["seed"], r["rule"]) == (t, s, rule)
            ]
            assert (
                top,
                admit,
                tie,
                str(float(value)) if pool else "",
                ctx.intent or "",
                gold,
            ) == tuple(
                pred[k] if k != "tie" else int(pred[k])
                for k in ["top", "admitted", "tie", "score", "intent", "gold"]
            )
            trace.append(
                dict(
                    task=t,
                    seed=s,
                    screen=page["sha256"],
                    instruction=view.instruction,
                    intent=ctx.intent or "",
                    targets=json.dumps(ctx.slots.get("targets")),
                    pool=len(pool),
                    rule=rule,
                    ranked=json.dumps(
                        [
                            dict(
                                id=i,
                                S=z["S"],
                                C=z["C"],
                                R=z["R"],
                                base=str(b),
                                total=str(q),
                            )
                            for q, i, b, z in ranking
                        ]
                    ),
                    top=top,
                    tie=tie,
                    threshold=tau / 100,
                    score=pred["score"],
                    admitted=admit,
                    gold=gold,
                    metric="match" if gold else "reject",
                    credit=int(admit == gold),
                    reason="no_intent_no_candidates"
                    if not pool
                    else ("correct_id" if admit == gold else "tie_id_order"),
                )
            )
    assert len(trace) == 150
    for rule in score.RULES:
        for metric in ["match", "reject"]:
            obs = [r for r in trace if r["rule"] == rule and r["metric"] == metric]
            allrows = [
                r
                for r in rows("predictions.csv")
                if r["rule"] == rule and bool(r["gold"]) == (metric == "match")
            ]
            num = sum(r["admitted"] == r["gold"] for r in allrows)
            (m,) = [
                r
                for r in rows("metrics.csv")
                if (r["rule"], r["task"], r["metric"]) == (rule, "all", metric)
            ]
            assert (num, len(allrows)) == (int(m["numerator"]), int(m["denominator"]))
            summaries.append(
                dict(
                    rule=rule,
                    metric=metric,
                    checkbox_n=len(obs),
                    checkbox_credit=sum(r["credit"] for r in obs),
                    total_n=len(allrows),
                    total_credit=num,
                )
            )
    score.save(out / "checkbox_trace.csv", trace)
    score.save(out / "retrieval.csv", summaries)


if __name__ == "__main__":
    assert __debug__
    replay(*map(Path, sys.argv[1:]))
