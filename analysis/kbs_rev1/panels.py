"""Views reuse slot identities. Select comparison support before any aggregation."""

import math, json
from collections import Counter
from functools import lru_cache
from itertools import combinations
from statistics import fmean, median
from common import group, read, save, infer, fam, BASE
from tgvp.projection import entropy, scheduled_entropy

S = "tgvp"
F = "free_json"


def views(data):
    d = group(data, "panel")
    main, rep, ext, orig, oa = [
        d[p,] for p in ["main", "replication", "all40", "original", "all36"]
    ]

    def nonsearch(rr):
        return [r for r in rr if not r["task"].startswith("search-engine")]

    def arms(rr, *names):
        return [r for r in rr if r["arm"] in names]

    formats = {r["task"] for r in main if r["arm"] == "natural_language"}
    formatted = [r for r in main if r["task"] in formats]
    complete = oa + arms(orig, S, F, "skillweaver")
    return dict(
        main=nonsearch(arms(main, S, F)),
        replication=nonsearch(arms(rep, S, F)),
        formats_joint=nonsearch(arms(formatted, S, F, "natural_language")),
        formats_no_json=arms(formatted, S, "natural_language"),
        main60=arms(
            main, S, "remove_template", "remove_slot_constraints", "without_validation"
        ),
        guided40=arms([r for r in main if r["route"] == "hit"], S, "template_guided"),
        rep12=arms(rep, S),
        all30=nonsearch(ext),
        all40=arms(ext, S, "b3_react"),
        original=orig,
        all36=complete,
    )


def mode(p):
    return "oa" if p in ("original", "all36") else "iid"


def mean(d, p):
    if not d:
        return None
    if mode(p) == "iid":
        return fmean(d.values())
    families = set(map(fam, d))
    return fmean(
        fmean(x for t, x in d.items() if fam(t) == f) for f in sorted(families)
    )


@lru_cache(None)
def rare(freqs, m):
    n = sum(freqs)
    return math.fsum(
        -j
        / m
        * math.log2(j / m)
        * math.comb(a, j)
        * math.comb(n - a, m - j)
        / math.comb(n, m)
        for a in freqs
        for j in range(max(1, m - n + a), min(m, a) + 1)
    )


def cell(rr, mapping):
    k = len(rr)
    assert k in (5, 20) and sorted(int(r["repeat"]) for r in rr) == list(
        range(1, k + 1)
    )
    a = [r[mapping] for r in rr if r[mapping]]
    b = [r[mapping] for r in rr if r[mapping] and r["failed"] == "0"]
    n = len(a)
    h = entropy(a)
    return dict(
        n=n,
        m=len(b),
        encodable=n / k,
        effective=len(b) / k,
        conditional=h,
        exec=scheduled_entropy(Counter(b), k),
        mm=h + (len(set(a)) - 1) / (2 * n * math.log(2)) if n >= 2 else None,
        freqs=tuple(sorted(Counter(a).values())),
    )


def projection(panels):
    arms = []
    paired = []
    bias = []
    items = []
    check = {}
    for panel, records in panels.items():
        for (model,), rr in sorted(group(records, "model").items()):
            cells = {}
            for (arm,), data in group(rr, "arm").items():
                if arm in ["skillweaver", "b3_react"]:
                    continue
                row = dict(
                    panel=panel,
                    model=model,
                    arm=arm,
                    n=len(data),
                    delivered=sum(int(r["delivered"]) for r in data),
                )
                cells[arm] = {}
                for rule in ["lenient", "strict"]:
                    x = {i: cell(g, rule) for (i,), g in group(data, "task").items()}
                    cells[arm][rule] = x
                    for i, v in x.items():
                        if rule == "lenient":
                            check[panel, model, arm, i] = v
                        items.append(
                            dict(
                                panel=panel,
                                model=model,
                                arm=arm,
                                task=i,
                                rule=rule,
                                **v,
                            )
                        )
                    row.update(
                        {
                            rule + "_" + k: v
                            for k, v in dict(
                                encodable=sum(v["n"] for v in x.values()),
                                effective=sum(v["m"] for v in x.values()),
                                success_unencodable=sum(
                                    r["success"] == "1"
                                    and not r[rule]
                                    and r["delivered"] == "1"
                                    for r in data
                                ),
                                missing_success=sum(
                                    r["success"] == "1" and r["delivered"] == "0"
                                    for r in data
                                ),
                                conditional_n=sum(v["n"] >= 2 for v in x.values()),
                                conditional=mean(
                                    {
                                        i: v["conditional"]
                                        for i, v in x.items()
                                        if v["n"] >= 2
                                    },
                                    panel,
                                ),
                                exec=mean({i: v["exec"] for i, v in x.items()}, panel),
                            ).items()
                        }
                    )
                arms.append(row)
            for a, b in combinations(
                sorted(cells, key=lambda a: (a != S, a != F, a)), 2
            ):
                base = dict(panel=panel, model=model, left=a, right=b)
                contrasts = {
                    name: base | dict(metric=name)
                    for name in ["encodable", "effective", "conditional", "exec"]
                }
                for rule in ["lenient", "strict"]:
                    x, y = cells[a][rule], cells[b][rule]
                    assert x.keys() == y.keys()
                    ok = [i for i in x if min(x[i]["n"], y[i]["n"]) >= 2]
                    br = base | dict(
                        rule=rule,
                        pairs=len(ok),
                        unequal=sum(x[i]["n"] != y[i]["n"] for i in ok),
                        excluded="|".join(sorted(set(x) - set(ok))),
                    )
                    for key in [*contrasts, "mm", "rarefied"]:
                        tasks = ok if key in ("conditional", "mm", "rarefied") else x

                        def calc(z, i):
                            return (
                                z[i][key]
                                if key != "rarefied"
                                else rare(z[i]["freqs"], min(x[i]["n"], y[i]["n"]))
                            )

                        l = {i: calc(x, i) for i in tasks}
                        r = {i: calc(y, i) for i in tasks}
                        point, low, high = infer(
                            {i: l[i] - r[i] for i in tasks}, mode(panel)
                        )
                        summary = dict(
                            n=len(tasks),
                            left_mean=mean(l, panel),
                            right_mean=mean(r, panel),
                            delta=point,
                            low=low,
                            high=high,
                        )
                        if key in contrasts:
                            contrasts[key].update(
                                {rule + "_" + k: v for k, v in summary.items()}
                            )
                        if key in ("conditional", "mm", "rarefied"):
                            br.update(
                                {
                                    key + "_" + k: v
                                    for k, v in summary.items()
                                    if k != "n"
                                }
                            )
                            br[key + "_excludes_zero"] = (
                                int(low > 0 or high < 0) if low is not None else None
                            )
                    bias.append(br)
                paired.extend(contrasts.values())
    for r in read("pse_check"):
        c = check[tuple(r[k] for k in ("panel", "model", "arm", "task"))]
        assert (
            c["n"] == int(r["n"]) and abs(c["conditional"] - float(r["graph"])) < 1e-10
        )
    for r in read("contrasts"):
        if r["metric"] == "native_success":
            continue
        key = "effective" if r["metric"] == "rate" else r["metric"]
        match = next(
            z
            for z in paired
            if (z["panel"], z["model"], z["left"], z["right"], z["metric"])
            == (r["panel"], r["model"], S, F, key)
        )
        assert (
            int(r["n_pairs"]) == match["lenient_n"]
            and abs(float(r["difference"]) - match["lenient_delta"]) < 1e-9
        ), (match, r)
        assert all(
            abs(float(r["ci_" + k]) - match["lenient_" + k]) < 1e-8
            for k in ["low", "high"]
        )
    save(
        "A3_success_exclusions",
        [
            dict(
                panel=p,
                model=r["model"],
                arm=r["arm"],
                task=r["task"],
                repeat=r["repeat"],
                rule=rule,
            )
            for p, rr in panels.items()
            for r in rr
            if r["arm"] not in ["skillweaver", "b3_react"]
            and r["delivered"] == "1"
            and r["success"] == "1"
            for rule in ("lenient", "strict")
            if not r[rule]
        ],
    )
    for r in read("legacy_arms"):
        if r["panel"] not in ["main", "replication"]:
            continue
        z = next(z for z in arms if (z["panel"], z["arm"]) == (r["panel"], r["method"]))
        assert (
            int(r["encodable"]) == z[r["mapping"] + "_encodable"]
            and int(r["effective_deliveries"]) == z[r["mapping"] + "_effective"]
        )
    for r in read("extension_arms"):
        if r["scope"] != "all30" or r["arm"] == "b3_react":
            continue
        z = next(
            z
            for z in arms
            if (z["panel"], z["model"], z["arm"]) == ("all30", r["model"], r["arm"])
        )
        for rule in ("lenient", "strict"):
            assert (
                int(r["m_" + rule]) == z[rule + "_effective"]
                and abs(float(r["exec_" + rule]) - z[rule + "_exec"]) < 1e-10
            )
    save("A3_arms", arms)
    save("A3_paired", paired)
    save("A3_bias", bias)
    save("A3_cells", items)


def panel_details(panels):
    summaries = []
    tasks = []
    protocol = []
    for panel, rows in panels.items():
        for (task,), rr in sorted(group(rows, "task").items()):
            r = rr[0]
            assert len(group(rr, "route", "template", "fallback")) == 1
            tasks.append(
                dict(
                    panel=panel,
                    task=task,
                    variant=fam(task)
                    if mode(panel) == "oa"
                    else task.split("-test-")[0],
                    family=r["family"],
                    route=r["route"],
                    template=r["template"],
                    reason=r["fallback"],
                )
            )
        for (model, arm), data in sorted(group(rows, "model", "arm").items()):
            for route in ["all", "hit", "fallback"]:
                g = [r for r in data if route == "all" or r["route"] == route]
                if not g:
                    continue
                groups = group(g, "task")
                successes = sum(int(r["success"]) for r in g)
                wall = [float(r["wall"]) for r in g if r["wall"]]
                row = dict(
                    panel=panel,
                    model=model,
                    arm=arm,
                    route=route,
                    instances=len(groups),
                    runs=len(g),
                    successes=successes,
                    rate=successes / len(g),
                    all_k=sum(
                        all(r["success"] == "1" for r in z) for z in groups.values()
                    ),
                    requests=sum(int(r["requests"]) for r in g),
                    median_wall_s=median(wall) if wall else None,
                    wall_n=len(wall),
                    known_usd=round(math.fsum(float(r["usd"]) for r in g), 12),
                    unknown=sum(int(r["unknown"]) for r in g),
                )
                summaries.append(row)
                if model == "M1" and (
                    panel == "original"
                    and route == "all"
                    or panel == "all36"
                    and route != "all"
                ):
                    if (
                        panel == "all36"
                        and route == "hit"
                        and arm in [S, F, "skillweaver"]
                    ):
                        continue
                    left = {r["task"]: [] for r in g}
                    for r in rows:
                        if r["model"] == model and r["arm"] == S and r["task"] in left:
                            left[r["task"]].append(int(r["success"]))
                    delta, lo, hi = infer(
                        {
                            i: fmean(left[i]) - fmean(int(r["success"]) for r in vals)
                            for (i,), vals in groups.items()
                        },
                        "oa",
                    )
                    protocol.append(
                        dict(
                            block="E1-12" if route == "fallback" else "original-24",
                            source="original" if panel == "original" else "extension",
                            sestina_minus_arm=delta,
                            low=lo,
                            high=hi,
                            **row,
                        )
                    )
    for r in read("outcomes"):
        if r["panel"] not in (
            "main",
            "replication",
            "all30",
            "all40",
            "original",
            "all36",
        ):
            continue
        z = next(
            z
            for z in summaries
            if (z["panel"], z["model"], z["arm"], z["route"])
            == (r["panel"], r["model"], r["arm"], "all")
        )
        assert all(
            int(r[key]) == z[key]
            for key in ("instances", "runs", "successes", "all_k", "requests")
        ), (r, z)
    save("A4_performance", summaries)
    save("A4_protocol", protocol)
    save("A4_tasks", tasks)
    save(
        "A4_inventory",
        [
            dict(
                panel=p,
                variant=t,
                route=r,
                template=tid,
                reason=reason,
                instances=len(g),
            )
            for (p, t, r, tid, reason), g in group(
                tasks, "panel", "variant", "route", "template", "reason"
            ).items()
        ],
    )
    templates = []
    for key, count in [
        ("checkbox-select-and-submit", 0),
        ("paragraph-word-and-submit", 0),
        ("adjust-spinner-and-submit", 0),
        ("purchase", 4),
        ("order_answer", 1),
    ]:
        raw = (BASE / "templates" / (key + ".json")).read_text()
        d = json.loads(raw)
        templates.append(
            dict(
                template=key,
                fixed_nodes=len(d["steps"]),
                fixed_slots=len(d.get("slots", {})),
                nodes_per_target=int("for_each" in d),
                slots_per_target=int("for_each" in d),
                lines=len(raw.splitlines()),
                source_bindings=count,
            )
        )
    save("A4_templates", templates)
    assert len(group(read("screening"), "task")) == 24
    memory = read("memory")
    for r in read("extension_c_memory"):
        if r["arm"] == "b1_memory":
            assert sum(z["model"] == r["model"] for z in memory) == int(
                r["unsupported_action"]
            )
    save(
        "A4_memory",
        [
            dict(model=m, action=a, role=r, n=len(g))
            for (m, a, r), g in sorted(group(memory, "model", "action", "role").items())
        ],
    )
    refs = {(r["model"], r["task"], r["repeat"]): r for r in read("refine")}
    matches = read("extension_c_refine_matches")
    for r in matches:
        key = r["model"], r["instance_id"]
        adopt = refs[*key, r["adopted_repeat"]]
        assert (adopt["first"], adopt["final"], adopt["success"]) == (
            r["first_sha256"],
            r["delivered_sha256"],
            r["adopted_success"],
        )
        peers = [refs[*key, j] for j in r["peer_repeats"].split(",") if j]
        assert all(v["final"] == adopt["first"] for v in peers) and sum(
            int(v["success"]) for v in peers
        ) == int(r["peer_successes"])
        if j := r["disjoint_peer_repeat"]:
            peer = refs[*key, j]
            assert peer in peers
            assert {
                ("1", "0"): "loss",
                ("0", "1"): "gain",
                ("1", "1"): "both_success",
                ("0", "0"): "both_failure",
            }[peer["success"], adopt["success"]] == r["disjoint_contrast"]
    refined = []
    for r in read("extension_c_refine"):
        if r["branch"] != "adopted_revision":
            continue
        g = [x for x in matches if x["model"] == r["model"]]
        assert len(g) == int(r["slots"])
        for col in ["peer_contrast", "disjoint_contrast"]:
            c = Counter(x[col] for x in g)
            for key in [
                "gain",
                "loss",
                "both_success",
                "both_failure",
                "mixed",
                "unmatched",
            ]:
                assert c[key] == int(r[col + "_" + key])
            refined.append(
                dict(
                    model=r["model"],
                    comparison=col,
                    adopted=len(g),
                    final_success=r["native_success"],
                    **{
                        k: c[k]
                        for k in (
                            "gain",
                            "loss",
                            "both_success",
                            "both_failure",
                            "mixed",
                            "unmatched",
                        )
                    },
                )
            )
    save("A4_refine", refined)
    oa = []
    for (m,), rr in group(
        [r for r in refs.values() if r["panel"] == "all36"], "model"
    ).items():
        c = Counter()
        for (task,), g in group(rr, "task").items():
            for r in g:
                if not (r["first"] and r["final"] and r["first"] != r["final"]):
                    continue
                peers = {v["success"] for v in g if v["final"] == r["first"]}
                category = (
                    "unmatched"
                    if not peers
                    else "mixed"
                    if len(peers) > 1
                    else {
                        "10": "loss",
                        "01": "gain",
                        "11": "both_success",
                        "00": "both_failure",
                    }[next(iter(peers)) + r["success"]]
                )
                c[category] += 1
        oa.append(
            dict(
                model=m,
                changed=c.total(),
                **{
                    k: c[k]
                    for k in (
                        "gain",
                        "loss",
                        "both_success",
                        "both_failure",
                        "mixed",
                        "unmatched",
                    )
                },
            )
        )
    save("A4_openapps_refine", oa)
