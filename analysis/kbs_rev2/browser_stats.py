from itertools import combinations
from statistics import mean

from stats_io import D, boot, get, group, save


def export():
    from local import R, batch, put
    from local import get as read

    rows = []
    for p in sorted((R / "mini").glob("*.json")):
        x = read(p)
        x.pop("evidence")
        for side in ["direct", "full"]:
            x.update({side + "_" + k: v for k, v in x.pop(side).items()})
        rows.append(x)
    assert len(rows) == 1600
    put(D / "E1b_evidence.json", rows)
    real = {
        (r["start"], r["repeat"]): r
        for r in (read(p)["row"] for p in sorted((R / "oa_logs").glob("*.json")))
    }
    if len(real) != 60:
        return
    pairs = []
    for f in sorted(batch("M5", True).glob("*__free_json__*")):
        k, _, j = f.name.split("__")
        y = read(f / "result.json")["native_success"]
        second = read(f.with_name(f.name.replace("free_json", "tgvp")) / "result.json")[
            "native_success"
        ]
        pairs.append(
            {
                "start": k,
                "repeat": int(j),
                "free_json": y,
                "original": second,
                "counterfactual": real[k, int(j)]["native_success"]
                if k.startswith("e1-")
                else second,
            }
        )
    put(D / "E1a_evidence.json", {"pairs": pairs, "real": list(real.values())})


def oa(out):
    data = get("E1a_evidence.json")
    rows = data["real"]
    pairs = data["pairs"]
    assert (
        len(rows) == len(group(rows, "start", "repeat")) == 60
        and len(group(rows, "start")) == 12
    )
    assert all(
        x["validation_decision"].startswith("accept")
        and x["initial_reward"] == 0
        and 0 < x["actions_taken"] <= 24
        and x["wall_s"] < 120
        and x["native_success"] == int(x["upstream_reward"] == 1)
        for x in rows
    )
    assert (
        len(pairs) == len(group(pairs, "start", "repeat")) == 180
        and sum(x["original"] for x in pairs) == 120
        and sum(x["free_json"] for x in pairs) == 122
    )
    for r in rows:
        (p,) = group(pairs, "start", "repeat")[r["start"], r["repeat"]]
        assert not p["original"] and p["counterfactual"] == r["native_success"]
    save(out, "E1a_slots", rows)
    save(out, "E1a_pairs", pairs)
    totals = []
    for name, rr in [
        ("e1", [p for p in pairs if p["start"].startswith("e1-")]),
        ("all36", pairs),
    ]:
        units = list(group(rr, "start").values())
        assert all(len(u) == 5 for u in units)
        diff = [mean(x["counterfactual"] - x["free_json"] for x in u) for u in units]
        lo, hi = boot(diff)
        import numpy as np

        rng = np.random.default_rng(7102)
        strat = []
        for family in sorted({r["start"].split("-")[0] for r in rr}):
            ds = [
                mean(x["counterfactual"] - x["free_json"] for x in u)
                for u in units
                if u[0]["start"].split("-")[0] == family
            ]
            strat.append(rng.choice(ds, size=(10000, len(ds))).mean(axis=1))
        slo, shi = np.quantile(np.mean(strat, axis=0), [0.025, 0.975])
        totals.append(
            {
                "strat_low": slo,
                "strat_high": shi,
                "panel": name,
                "n": len(rr),
                "success": sum(x["counterfactual"] for x in rr),
                "rate": mean(x["counterfactual"] for x in rr),
                "all5": sum(all(x["counterfactual"] for x in u) for u in units),
                "starts": len(units),
                "free": sum(x["free_json"] for x in rr),
                "difference": mean(diff),
                "low": lo,
                "high": hi,
                "new_requests": 0,
            }
        )
    save(out, "E1a_summary", totals)


def mini(out):
    rows = get("E1b_evidence.json")
    assert len(group(rows, "model", "instance", "repeat")) == len(rows) == 1600
    levels = {
        "invalid_dsl": 1,
        "invalid_json": 1,
        "invalid_output": 2,
        "missing_input": 2,
        "invalid_reference": 3,
        "incompatible_binding": 3,
        "unspecified_source": 3,
        "wrong_source": 4,
        "missing_target": 5,
        "invalid_order": 5,
    }
    for r in rows:
        b = r["v1"] in ("reject", "revise")
        ex = r["source"] == "chrome"
        assert b == (r["source"] in ("chrome", "non_executable"))
        r["layer"] = (
            "L" + str(min(levels[c] for c in r["errors"].split("|"))) if b else "NA"
        )
        for field in ["delivered", "native_success", "risk"]:
            r["r0_" + field] = 0 if b else r["full_" + field]
            if not b:
                assert r["direct_" + field] == r["full_" + field]
        for side in ["direct", "r0", "full"]:
            r[side + "_unknown"] = int(r[side + "_risk"] is None)
            r[side + "_undelivered"] = 1 - r[side + "_delivered"]
        success = r["full_native_success"]
        held = r["full_undelivered"]
        failed = ex and not r["direct_native_success"]
        ok = ex and not failed
        for k, v in {
            "blocked": b,
            "nonexec": r["source"] == "non_executable",
            "missing": r["source"] == "no_draft",
            "executable": ex,
            "direct_failed": failed,
            "confirmed_error": failed and r["direct_risk"] == 1,
            "rescued": failed and success,
            "withheld": failed and held,
            "withheld_error": failed and held and r["direct_risk"] == 1,
            "still_failed": failed and not held and not success,
            "intervened_success": ok,
            "retained": ok and success,
            "lost_held": ok and held,
            "lost_delivered": ok and not success and not held,
        }.items():
            r[k] = int(v)
    save(out, "E1b_slots", rows)
    summary = []
    strata = []
    intervals = []
    known = []
    decomposition = []
    for (m,), rr in group(rows, "model").items():
        search = [r for r in rr if r["instance"].startswith("search")]
        shared = [r for r in rr if r not in search and r["route"] == "fallback"]
        assert len(shared) == 300 and len(search) == 200
        for scope, rs in [
            ("shared15_fallback", shared),
            ("search10", search),
            ("all25_fallback", shared + search),
            ("all30", [r for r in rr if not r["instance"].startswith("search")]),
            ("all40", rr),
        ]:
            base = {"model": m, "panel": scope, "n": len(rs)}
            units = list(group(rs, "instance").values())
            assert all(len(u) == 20 for u in units)
            for layer in ["all", "L1", "L2", "L3", "L4", "L5"]:
                sub = [r for r in rs if layer == "all" or r["layer"] == layer]
                cnt = {
                    k: sum(r[k] for r in sub)
                    for k in list(rows[0])[list(rows[0]).index("blocked") :]
                }
                strata.append(
                    base
                    | {"layer": layer, "layer_n": len(sub)}
                    | cnt
                    | {
                        "over_intervention": cnt["intervened_success"]
                        / cnt["executable"]
                        if cnt["executable"]
                        else "",
                        "loss_per_block": (cnt["lost_held"] + cnt["lost_delivered"])
                        / cnt["blocked"]
                        if cnt["blocked"]
                        else "",
                    }
                )
            fields = ["risk", "native_success", "undelivered", "unknown"]
            for side in ["direct", "r0", "full"]:
                summary.append(
                    base
                    | {"arm": side}
                    | {k: sum(r[side + "_" + k] or 0 for r in rs) for k in fields}
                )
            for a, b in combinations(["direct", "r0", "full"], 2):
                matched = [
                    [
                        r[b + "_risk"] - r[a + "_risk"]
                        for r in u
                        if r[b + "_risk"] is not None and r[a + "_risk"] is not None
                    ]
                    for u in units
                ]
                means = [mean(d) for d in matched if d]
                lo, hi = boot(means)
                known.append(
                    base
                    | {
                        "contrast": b + "-" + a,
                        "known_pairs": sum(map(len, matched)),
                        "instances": len(means),
                        "delta": mean(means),
                        "low": lo,
                        "high": hi,
                    }
                )
                for k in fields:
                    diff = [
                        mean((r[b + "_" + k] or 0) - (r[a + "_" + k] or 0) for r in u)
                        for u in units
                    ]
                    lo, hi = boot(diff)
                    intervals.append(
                        base
                        | {
                            "contrast": b + "-" + a,
                            "metric": k,
                            "delta": mean(diff),
                            "low": lo,
                            "high": hi,
                        }
                    )
            for k in [
                "blocked",
                "nonexec",
                "confirmed_error",
                "rescued",
                "withheld_error",
                "intervened_success",
                "lost_held",
                "lost_delivered",
            ]:
                rates = [mean(r[k] for r in u) for u in units]
                lo, hi = boot(rates)
                decomposition.append(
                    base
                    | {
                        "event": k,
                        "per_scheduled_slot": mean(rates),
                        "low": lo,
                        "high": hi,
                    }
                )
    save(out, "E1b_event_intervals", decomposition)
    save(out, "E1b_known_risk", known)
    save(out, "E1b_summary", summary)
    save(out, "E1b_layers", strata)
    save(out, "E1b_intervals", intervals)


if __name__ == "__main__":
    export()
    mini(D)
    if (D / "E1a_evidence.json").exists():
        oa(D)
