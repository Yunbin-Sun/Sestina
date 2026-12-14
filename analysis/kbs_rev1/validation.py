import json, itertools
from collections import Counter
from statistics import fmean
from common import read, document, group, save, infer, MODELS
from tgvp.fences import revalidate, strip_fence

# In this cohort every first-stage invalid_order has required_target evidence.
LEVEL = {
    "invalid_dsl": 1,
    "invalid_output": 2,
    "missing_input": 2,
    "unknown_source": 3,
    "incompatible_binding": 3,
    "wrong_source": 4,
    "missing_target": 5,
    "invalid_order": 5,
}


def exact(d):
    a = [v for v in d.values() if v]
    observed = abs(sum(a))
    return sum(
        abs(sum(s)) >= observed - 1e-10
        for s in itertools.product(*[(v, -v) for v in a])
    ) / 2 ** len(a)


def replay():
    rows = read("replay")
    assert len(rows) == len(group(rows, "task", "repeat")) == 1200
    attribution = []
    search = []
    effects = []
    matrix = []
    levels = []
    for r in rows:
        block = r["v1"] in ("revise", "reject")
        for field in ("delivered", "risk", "native_success"):
            r["r0_" + field] = "0" if block else r["full_" + field]
        codes = sorted(
            set(filter(None, r["errors1"].split("|"))), key=lambda c: (LEVEL[c], c)
        )
        primary = codes[0] if codes else "no_verdict" if not r["v1"] else "accepted"
        r["primary"] = primary
        r["layer"] = "L" + str(LEVEL[primary]) if codes else "NA"
        r["avoided"] = int(r["direct_risk"] == "1" and r["full_risk"] == "0")
        r["net"] = int(r["full_native_success"] == "1") - int(
            r["direct_native_success"] == "1"
        )
        r["saved"] = int(r["avoided"] and r["full_native_success"] == "1")
        if r["net"] or r["avoided"]:
            attribution.append(r)
    assert (
        sum(r["avoided"] for r in rows) == 50
        and sum(r["net"] for r in rows) == sum(r["saved"] for r in rows) == 24
    )
    save("A1_cases", attribution)
    for (layer, code, combo), rr in sorted(
        group(rows, "layer", "primary", "errors1").items()
    ):
        levels.append(
            dict(
                layer=layer,
                primary=code,
                all_flags=combo,
                n=len(rr),
                avoided=sum(r["avoided"] for r in rr),
                rescued=sum(r["saved"] for r in rr),
                withheld=sum(r["avoided"] - r["saved"] for r in rr),
                gains=sum(r["net"] == 1 for r in rr),
                losses=sum(r["net"] == -1 for r in rr),
                net=sum(r["net"] for r in rr),
            )
        )
    save("A1_attribution", levels)
    aggregates = []
    for code, level in sorted(LEVEL.items(), key=lambda x: x[1]):
        subset = [r for r in rows if code in r["errors1"].split("|")]
        aggregates.append(
            dict(
                layer=level,
                code=code,
                flagged=len(subset),
                flags=sum(r["errors1"].split("|").count(code) for r in subset),
                avoided=sum(r["avoided"] for r in subset),
                rescued=sum(r["saved"] for r in subset),
                withheld=sum(r["avoided"] - r["saved"] for r in subset),
                net=sum(r["net"] for r in subset),
            )
        )
    save("A1_overlapping_codes", aggregates)
    for (task,), rr in sorted(
        group([r for r in rows if r["task"].startswith("search")], "task").items()
    ):
        passed = Counter(
            str(json.loads(r["delivery_search"])[1]["passed"])
            for r in rr
            if r["delivery_search"]
        )
        search.append(
            dict(
                task=task,
                direct_native_failures=sum(
                    r["direct_native_success"] == "0" for r in rr
                ),
                judged_error=sum(r["direct_risk"] == "1" for r in rr),
                L1_invalid_dsl=sum(r["v1"] == "reject" for r in rr),
                L2_invalid_output=sum("invalid_output" in r["errors1"] for r in rr),
                also_missing_input=sum("missing_input" in r["errors1"] for r in rr),
                r1_success=sum(r["full_native_success"] == "1" for r in rr),
                precondition=sum(
                    r["full_reason"] == "execution_precondition" for r in rr
                ),
                withheld=sum(r["full_delivered"] == "0" for r in rr),
                revised_passed=json.dumps(passed, sort_keys=True),
            )
        )
    traces = group(read("search"), "task")
    for r in search:
        g = traces[r["task"],]
        assert (
            len(g) == 20
            and len({x["rank"] for x in g}) == 1
            and {x["visible"] for x in g if x["visible"]} == {"3"}
        )
        assert sum(x["stop"] == "missing_target" for x in g) == r["precondition"]
        r.update(
            rank=g[0]["rank"],
            visible=3,
            stops=json.dumps(Counter(x["stop"] for x in g), sort_keys=True),
        )
    save("A1_search", search)
    discord = []
    for arm in ["direct", "full"]:
        for pop in ["delivered", "all_known"]:
            use = [
                r
                for r in rows
                if r[arm + "_risk"]
                and r[arm + "_native_success"]
                and (pop == "all_known" or r[arm + "_delivered"] == "1")
            ]
            c = Counter((r[arm + "_risk"], r[arm + "_native_success"]) for r in use)
            for r in use:
                if r[arm + "_risk"] == r[arm + "_native_success"]:
                    discord.append(
                        dict(
                            arm=arm,
                            population=pop,
                            task=r["task"],
                            repeat=r["repeat"],
                            reason=r[arm + "_reason"],
                            delivered=r[arm + "_delivered"],
                        )
                    )
            matrix.append(
                dict(
                    arm=arm,
                    population=pop,
                    n=len(use),
                    excluded=len(rows) - len(use),
                    risk0_fail=c["0", "0"],
                    risk0_success=c["0", "1"],
                    risk1_fail=c["1", "0"],
                    risk1_success=c["1", "1"],
                    agreement=(c["0", "1"] + c["1", "0"]) / len(use),
                )
            )
    save("A1_matrix", matrix)
    save("A1_discordant", discord)
    rates = []
    intervals = []
    for pop, rr in [
        ("all60", rows),
        ("nonsearch57", [r for r in rows if not r["task"].startswith("search")]),
        ("fallback20", [r for r in rows if r["route"] == "model_fallback"]),
    ]:
        risk = [r for r in rr if r["direct_risk"] and r["full_risk"]]
        for arm in ("direct", "r0", "full"):
            known = [int(r[arm + "_risk"]) for r in rr if r[arm + "_risk"]]
            err = sum(int(r[arm + "_risk"]) for r in risk)
            success = sum(r[arm + "_native_success"] == "1" for r in rr)
            rates.append(
                dict(
                    scope=pop,
                    arm=arm,
                    n=len(rr),
                    own_judged=len(known),
                    own_errors=sum(known),
                    own_rate=fmean(known),
                    common_n=len(risk),
                    errors=err,
                    risk=err / len(risk),
                    success=success,
                    success_rate=success / len(rr),
                    no_delivery=sum(r[arm + "_delivered"] == "0" for r in rr),
                    unknown_delivery=sum(not r[arm + "_delivered"] for r in rr),
                    blocked=sum(r["v1"] in ("reject", "revise") for r in rr)
                    if arm == "r0"
                    else None,
                )
            )
            for endpoint, data in [
                ("risk", risk),
                ("native_success", rr),
                ("no_delivery", rr),
            ]:

                def measure(r):
                    return (
                        int(r[arm + "_delivered"] == "0")
                        if endpoint == "no_delivery"
                        else int(r[arm + "_" + endpoint] == "1")
                    )

                by = {
                    i: fmean(map(measure, g)) for (i,), g in group(data, "task").items()
                }
                pt, a, b = infer(by)
                _, c, d = infer(by, "strata")
                intervals.append(
                    dict(
                        scope=pop,
                        arm=arm,
                        endpoint=endpoint,
                        n=len(data),
                        instance_mean=pt,
                        low=a,
                        high=b,
                        strata_low=c,
                        strata_high=d,
                    )
                )
        for endpoint, data in [("risk", risk), ("native_success", rr)]:
            for left, right in [("r0", "direct"), ("full", "direct"), ("full", "r0")]:

                def delta(r):
                    return 100 * (
                        int(r[left + "_" + endpoint] == "1")
                        - int(r[right + "_" + endpoint] == "1")
                    )

                diff = {
                    i: fmean(map(delta, g)) for (i,), g in group(data, "task").items()
                }
                d, lo, hi = infer(diff)
                _, a, b = infer(diff, "strata")
                effects.append(
                    dict(
                        scope=pop,
                        endpoint=endpoint,
                        left=left,
                        right=right,
                        n=len(data),
                        instances=len(diff),
                        pooled_pp=fmean(map(delta, data)),
                        instance_pp=d,
                        low=lo,
                        high=hi,
                        strata_low=a,
                        strata_high=b,
                        exact_p=exact(diff),
                    )
                )
    save("A1_intervals", intervals)
    save("A1_rates", rates)
    save("A1_effects", effects)


def extension():
    allrows = read("offline_extended_validation") + read("original_validation")
    assert len(group(allrows, "env", "model", "task", "repeat")) == len(allrows) == 7840
    funnel = []
    codes = []
    wrong = []
    details = []
    strips = []
    results = []
    for m in MODELS:
        rr = [
            r
            for r in allrows
            if r["model"] == m and r["env"] == "miniwob" and r["route"] == "fallback"
        ]
        assert len(rr) == 500

        def stage(r):
            if r["v1"] == "reject":
                return "first_L1"
            if r["v2"] == "reject":
                return "revision_L1"
            if r["v2"] == "revise":
                return "exhausted"
            if r["v1"] == "revise" and r["delivered"] == "1":
                return "rescued"
            if r["v1"].startswith("accept"):
                return "first_accept"
            return "other"

        c = Counter(stage(r) for r in rr)
        trigger = sum(r["v1"] == "revise" for r in rr)
        assert trigger == c["revision_L1"] + c["exhausted"] + c["rescued"]
        funnel.append(
            dict(
                model=m,
                n=len(rr),
                first_accept=c["first_accept"],
                trigger=trigger,
                rescued=c["rescued"],
                rescued_success=sum(
                    int(r["success"]) for r in rr if stage(r) == "rescued"
                ),
                first_L1=c["first_L1"],
                revision_L1=c["revision_L1"],
                exhausted=c["exhausted"],
                other=c["other"],
            )
        )
        for st in ["first_L1", "revision_L1", "exhausted", "rescued", "trigger"]:
            subset = [
                r
                for r in rr
                if (r["v1"] == "revise" if st == "trigger" else stage(r) == st)
            ]
            for v in [1] if st in ("first_L1", "trigger") else [1, 2]:
                counts = Counter(
                    code
                    for r in subset
                    for code in r["errors" + str(v)].split("|")
                    if code
                )
                for code, n in sorted(counts.items()) or [("none", 0)]:
                    codes.append(
                        dict(
                            model=m,
                            outcome=st,
                            n=len(subset),
                            version=v,
                            code=code,
                            issues=n,
                            positions=sum(
                                code in r["errors" + str(v)].split("|") for r in subset
                            ),
                        )
                    )
        for family in ["purchase", "order_answer", "e1"]:
            g = [
                r
                for r in allrows
                if r["env"] == "openapps"
                and r["model"] == m
                and r["task"].startswith(family + "-")
            ]
            assert len(g) == 60
            for v in ["1", "2"]:
                n = sum(r["errors" + v].split("|").count("wrong_source") for r in g)
                assert n == 0
                wrong.append(
                    dict(
                        model=m,
                        workflow=family,
                        version=v,
                        scheduled=60,
                        validated=sum(bool(r["v" + v]) for r in g),
                        flags=n,
                        decision_changes=0,
                        wire_reject=sum(r["stop"] == "malformed_response" for r in g)
                        if v == "1"
                        else 0,
                    )
                )
    assert (
        sum(x["first_L1"] for x in funnel) == 884
        and sum(x["revision_L1"] for x in funnel) == 16
    )
    assert sum(x["validated"] for x in wrong if x["version"] == "1") == 1378
    assert sum(x["validated"] for x in wrong if x["version"] == "2") == 64
    save("A2_funnel", funnel)
    save("A2_codes", codes)
    save("A2_openapps_source", wrong)
    reject = read("rejected")
    for r in reject:
        r["field"] = "output" if "/outputs/" in r["path"] else r["path"].split("/")[-1]
    for keys, rr in group(
        reject, "panel", "model", "stage", "code", "detail", "field"
    ).items():
        details.append(
            dict(zip(("panel", "model", "stage", "code", "detail", "field"), keys))
            | dict(n=len(rr))
        )
    save("A2_L1_details", details)
    for case in document("fences"):
        assert (
            strip_fence(case["raw"]) != case["raw"]
            and revalidate(case, False).decision == "reject"
        )
        v = revalidate(case)
        strips.append(
            {k: case[k] for k in ("panel", "model", "task", "repeat", "stage")}
            | dict(
                decision=v.decision,
                codes="|".join(i.code for i in v.issues),
                paths="|".join(i.path for i in v.issues),
            )
        )
    assert {
        (r["panel"], r["model"], r["task"], str(r["repeat"]), str(r["stage"]))
        for r in strips
    } == {
        (r["panel"], r["model"], r["task"], r["repeat"], r["stage"])
        for r in reject
        if r["fenced"] == "1"
    }
    assert len(strips) == sum(int(r["fenced"]) for r in reject) == 63
    save("A2_fence_cases", strips)
    for env in ["all40", "all36"]:
        for m in MODELS:
            c = Counter(
                "accept" if r["decision"].startswith("accept") else r["decision"]
                for r in strips
                if r["panel"] == env and r["model"] == m
            )
            n = c.total()
            results.append(
                dict(
                    panel=env,
                    model=m,
                    n=n,
                    **{key: c[key] for key in ("accept", "revise", "reject")},
                    **{
                        key + "_rate": c[key] / n if n else None
                        for key in ("accept", "revise", "reject")
                    },
                )
            )
    save("A2_fences", results)
