from collections import Counter
import json, math
from statistics import median, fmean
import numpy as np
from common import group, save, document, read, MODELS
from panels import S, F, views


def costs(panels):
    new = read("attempts")
    tokens = []
    prices = []
    sensitivity = []
    metadata = []
    rates = document("four-experiment-sampling")["rates"]
    batches = group(new, "batch")
    for batch, info in document("models").items():
        price = info["rates"]
        if isinstance(price, str):
            assert price == rates["version"]
            price = {k: v for k, v in rates.items() if k != "source"}
        for settings in info["parameters"]:
            assert not set(settings) & {"response_format", "tools", "functions"}
            base = {
                "openai": "api.openai.com/v1",
                "openrouter": "openrouter.ai/api/v1",
                "deepseek": "api.deepseek.com",
            }[info["provider"]]
            metadata.append(
                dict(
                    batch=batch,
                    model=info["model"],
                    provider=info["provider"],
                    missing_start=sum(x["has_start"] == "0" for x in batches[batch,]),
                    missing_end=sum(x["has_end"] == "0" for x in batches[batch,]),
                    interface=base + "/chat/completions",
                    request_fields=json.dumps(settings, sort_keys=True),
                    response_models="|".join(info["snapshots"]),
                    structured_output=False,
                    first_utc=info["first"],
                    last_utc=info["last"],
                    **price,
                )
            )
    save("A5_models", metadata)
    idx = group(new, "panel", "model", "arm", "task", "repeat")
    for r in read("slots"):
        attempts = idx.pop(
            tuple(r[k] for k in ("panel", "model", "arm", "task", "repeat")), []
        )
        assert (
            len(attempts) == int(r["requests"])
            and sum(not x["usd"] for x in attempts) == int(r["unknown"])
            and abs(math.fsum(float(x["usd"] or 0) for x in attempts) - float(r["usd"]))
            < 1e-10
        ), (r, attempts[:1])
    assert not idx
    request_views = views(new)
    for panel, rr in panels.items():
        if panel not in (
            "all30",
            "all36",
            "original",
            "main",
            "replication",
            "main60",
            "formats_joint",
            "formats_no_json",
            "guided40",
            "all40",
        ):
            continue
        g = group(request_views[panel], "model", "arm", "route")
        value = {}
        for (m, arm), data in group(rr, "model", "arm").items():
            if arm == "without_validation":
                continue
            attempts = g[m, arm, "hit"] + g[m, arm, "fallback"]
            t = dict(
                panel=panel,
                model=m,
                arm=arm,
                route="all",
                runs=len(data),
                requests=len(attempts),
            )
            tokens.append(token_summary(t, attempts))
        for (m, arm, route), data in sorted(group(rr, "model", "arm", "route").items()):
            if arm == "without_validation":
                continue
            attempts = g[m, arm, route]
            n = len(attempts)
            base = dict(
                panel=panel, model=m, arm=arm, route=route, runs=len(data), requests=n
            )
            tokens.append(token_summary(base.copy(), attempts))
            known = [float(r["usd"]) for r in attempts if r["usd"]]
            unknown = n - len(known)
            subtotal = math.fsum(known)
            totals = {"known": subtotal}
            units = {}
            for scenario, unit in [
                ("p10", np.quantile(known, 0.1) if known else None),
                ("mean", fmean(known) if known else None),
                ("p90", np.quantile(known, 0.9) if known else None),
            ]:
                assert unit is not None or unknown == 0
                units[scenario + "_per_missing"] = unit
                totals[scenario] = subtotal + unknown * (unit or 0)
            prices.append(
                base
                | dict(
                    unknown=unknown,
                    missing_reasons=json.dumps(
                        Counter(
                            r["missing"] or "unrecorded"
                            for r in attempts
                            if not r["usd"]
                        ),
                        sort_keys=True,
                    ),
                    **units,
                    **totals,
                )
            )
            for case, z in totals.items():
                value[m, arm, route, case] = (len(data), z)
        if panel not in ("all30", "all36", "original", "main", "replication"):
            continue
        for m in MODELS:
            if (m, S, "hit", "known") not in value:
                continue
            for case in ["known", "p10", "mean", "p90"]:
                rec = dict(panel=panel, model=m, scenario=case)
                d = {}
                for arm in (S, F):
                    total = 0
                    for route in ["hit", "fallback"]:
                        n, c = value.get((m, arm, route, case), (0, 0))
                        d[arm, route] = c / n if n else None
                        total += c
                    rec[arm] = round(total, 12)
                rec["delta"] = round(rec[S] - rec[F], 12)
                rec["cheaper"] = (
                    S if rec["delta"] < 0 else F if rec["delta"] > 0 else "tie"
                )
                # Both arms see the same mix. Solve (1-h)*d_fallback + h*d_hit <= 0.
                dh = d[S, "hit"] - d[F, "hit"]
                df = (
                    None
                    if d[S, "fallback"] is None
                    else d[S, "fallback"] - d[F, "fallback"]
                )
                assert dh <= 0
                h = None if df is None else df / (df - dh) if df > 0 else 0
                sensitivity.append(
                    rec
                    | dict(
                        hit_delta_per_run=dh, fallback_delta_per_run=df, min_coverage=h
                    )
                )
    bounds = []
    for (panel, m), rr in group(sensitivity, "panel", "model").items():
        scenarios = {x["scenario"]: x for x in rr}
        lo = scenarios["p10"][S] - scenarios["p90"][F]
        hi = scenarios["p90"][S] - scenarios["p10"][F]
        bounds.append(
            dict(
                panel=panel,
                model=m,
                optimistic=lo,
                pessimistic=hi,
                stable=S if hi < 0 else F if lo > 0 else "mixed",
            )
        )
    save("A5_opposite_tails", bounds)
    save("A5_tokens", tokens)
    save("A5_costs", prices)
    save("A5_sensitivity", sensitivity)


def token_summary(t, attempts):
    for k in (
        "prompt_tokens",
        "cached_tokens",
        "completion_tokens",
        "reasoning_tokens",
    ):
        a = [int(r[k]) for r in attempts if r[k]]
        t.update(
            {
                k + "_n": len(a),
                k + "_missing": len(attempts) - len(a),
                k + "_mean": fmean(a) if a else None,
                k + "_median": median(a) if a else None,
            }
        )
    return t
