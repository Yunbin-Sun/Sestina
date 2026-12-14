"""Independent v1 reconstruction. No model imports. Run at repository root."""

import csv, json, math, hashlib, sys
from collections import defaultdict, Counter
from fractions import Fraction as F
from pathlib import Path
from tgvp.miniwob_env import PageView, Control, PointerControl, catalog_screen
from tgvp.native_task_catalog import screen_sha256

V = Path("experiments/sestina_holdout_audit_v1")
E = Path("paper_polished/sestina/analysis/kbs_rev2")


def read(p):
    with p.open() as f:
        return list(csv.DictReader(f))


def write(p, rows):
    with p.open("x") as f:
        w = csv.DictWriter(f, fieldnames=rows[0])
        w.writeheader()
        w.writerows(rows)


def load(p):
    return json.loads(p.read_bytes())


def verify(p, base):
    for line in p.read_text().splitlines():
        h, k = line.split("  ", 1)
        assert hashlib.sha256((base / k).read_bytes()).hexdigest() == h, k


def interval(x, n, tail):
    # Invert the binomial distribution directly; independent of scipy.stats.beta.
    def upper(k):
        lo, hi = 0.0, 1.0
        for _ in range(80):
            p = (lo + hi) / 2
            if (
                sum(math.comb(n, j) * p**j * (1 - p) ** (n - j) for j in range(k + 1))
                > tail
            ):
                lo = p
            else:
                hi = p
        return hi

    return 1 - upper(n - x), upper(x)


def pagehash(x):
    p = x["page"]
    controls = tuple(
        PointerControl(**c) if "center" in c else Control(**c) for c in p["controls"]
    )
    return screen_sha256(
        catalog_screen(x["task"], PageView(0, p["instruction"], controls))
    )


def retrieve(out):
    for f, base in [
        ("SHA256SUMS", V),
        ("FROZEN.sha256", V),
        ("ENGINE.sha256", Path(".")),
        ("sample/SAMPLE.sha256", V / "sample"),
    ]:
        verify(V / f, base)
    for f in ("E2b_frozen.json", "E2b_competitors.json"):
        assert (V / f).read_bytes() == (E / f).read_bytes()
    pre = load(E / "E2b_screens.json")
    for k, a in pre.items():
        assert pagehash(a) == a["first_screen_sha256"]
    starts = load(V / "history.json")["starts"]
    old = {(t, s) for t, s, h, p in starts}
    old_h = {h for t, s, h, p in starts if h}
    old_h.update(
        x["source"]["first_screen_sha256"]
        for x in load(V / "E2b_frozen.json")["templates"]
    )
    pages = load(V / "sample/pages.json")
    profiles = defaultdict(list)
    for r in read(V / "scores/features.csv"):
        profiles[int(r["seed"])].append((r["id"], F(r["S"]), F(r["C"]), F(r["R"])))
    prior = defaultdict(list)
    for r in read(E / "E2b_features.csv"):
        if r["candidate"]:
            prior[r["instance"]].append(
                (r["candidate"], *map(float, (r["S"], r["C"], r["R"])))
            )

    def sig(features):
        return tuple(
            sorted(
                (k, round(float(s), 7), float(c), float(r)) for k, s, c, r in features
            )
        )

    seen = set()
    audit = []
    results = defaultdict(lambda: defaultdict(list))
    predictions = {
        (r["rule"], int(r["seed"])): r for r in read(V / "scores/predictions.csv")
    }
    assert len(predictions) == 450
    for x in pages:
        t, s, h = x["task"], x["seed"], x["sha256"]
        assert h == pagehash(x) and h not in old_h | seen and (t, s) not in old
        seen.add(h)
        same = [k for k, a in pre.items() if a["task"] == t]
        text = x["page"]["instruction"]
        pattern = sig(profiles[s])
        audit.append(
            dict(
                task=t,
                seed=s,
                screen=h,
                instruction_sha=hashlib.sha256(text.encode()).hexdigest(),
                identical_instruction=int(
                    any(text == pre[k]["page"]["instruction"] for k in same)
                ),
                feature_sha=hashlib.sha256(str(pattern).encode()).hexdigest(),
                seen_feature=int(any(pattern == sig(prior[k]) for k in same)),
                candidates=len(pattern),
            )
        )
        positive = t == "click-checkboxes-large"
        for rule, ws, alpha, tau in [
            ("Slot-only", 0, 0, 70),
            ("original", 6, 1, 70),
            ("optimized", 4, 3, 80),
        ]:
            q = [
                (((ws * S + (10 - ws) * C) * (10 - alpha) + 10 * alpha * R) / 100, k)
                for k, S, C, R in profiles[s]
            ]
            maximum = max((a for a, k in q), default=F(-1))
            choice = (
                min((k for a, k in q if a == maximum), default="")
                if 100 * maximum >= tau
                else ""
            )
            assert (
                choice == predictions[rule, s]["admitted"]
                and predictions[rule, s]["task"] == t
            )
            results[rule][t].append(
                choice == ("checkbox-select-and-submit" if positive else "")
            )
    write(out / "leakage.csv", audit)
    rows = []
    for t in sorted({r["task"] for r in audit}):
        g = [r for r in audit if r["task"] == t]
        rows.append(
            dict(
                task=t,
                n=len(g),
                unique_text=len({r["instruction_sha"] for r in g}),
                old_text=sum(r["identical_instruction"] for r in g),
                unique_features=len({r["feature_sha"] for r in g}),
                old_features=sum(r["seen_feature"] for r in g),
                no_pool=sum(not r["candidates"] for r in g),
            )
        )
    write(out / "overlap.csv", rows)
    metrics = read(V / "scores/metrics.csv")
    breakdown = []
    summary = []
    for rule, cells in results.items():
        totals = [0.0, 0.0, 0.0]
        for t, ys in cells.items():
            n = len(ys)
            x = sum(ys)
            w = 0.5 if t == "click-checkboxes-large" else 0.5 * n / 125
            l, u = interval(x, n, 0.025 / len(cells))
            breakdown.append(
                dict(rule=rule, task=t, success=x, n=n, weight=w, lower=l, upper=u)
            )
            totals = [a + w * b for a, b in zip(totals, [x / n, l, u])]
        (oldrow,) = [
            r
            for r in metrics
            if r["rule"] == rule and r["metric"] == "BA" and r["task"] == "all"
        ]
        diff = max(
            abs(a - float(oldrow[k]))
            for a, k in zip(totals, ["estimate", "lower", "upper"])
        )
        assert diff < 1e-12
        summary.append(
            dict(
                rule=rule,
                BA=totals[0],
                lower=totals[1],
                upper=totals[2],
                max_delta=diff,
            )
        )
    write(out / "BA_components.csv", breakdown)
    write(out / "BA.csv", summary)


def pathways(out):
    groups = defaultdict(list)
    details = []
    for r in read(V / "natural/attempts.csv"):
        if "openapps" not in r["source"]:
            continue
        p = Path(r["source"])
        if p.is_file():
            data = p.read_bytes()
            assert hashlib.sha256(data).hexdigest() == r["source_hash"]
            events = list(map(json.loads, data.splitlines()))
        else:
            events = [load(f) for f in sorted(p.glob("*.json"))]
        route = next((e.get("path") for e in events if e["kind"] == "route"), "")
        assert route == r["route"]
        raw = next(
            (
                e["raw"]
                for e in events
                if e["kind"] in ["first_draft", "candidate"]
                and e.get("version", 1) == 1
            ),
            "",
        )
        if not raw:
            raw = next(
                (
                    e["raw"]
                    for e in events
                    if e["kind"] == "malformed_response"
                    and e.get("phase") == "first_draft"
                ),
                "",
            )
        assert (hashlib.sha256(raw.encode()).hexdigest() if raw else "") == r["raw_sha"]
        called = any(
            e["kind"] == "request_started"
            and e["phase"] in ("first_draft", "generation")
            for e in events
        )
        reused = any(
            e["kind"] == "request_reused" and e["phase"] == "first_draft"
            for e in events
        )
        if reused:
            prior_logs = [
                l for l in p.parent.glob("attempt-*.jsonl") if l.name < p.name
            ]
            assert any(
                e["kind"] == "first_draft" and e["raw"] == raw
                for l in prior_logs
                for e in map(json.loads, l.read_bytes().splitlines())
            )
        method = r["method"]
        label = {
            "A": "Sestina",
            "tgvp": "Sestina",
            "B": "NoTemplate",
            "C": "ModelSlots",
            "D": "FreeJSON",
            "free_json": "FreeJSON",
            "b1_memory": "Memory",
            "b2_refine": "Refine",
            "E": "Skills",
            "skillweaver": "Skills",
        }[method]
        if route == "template_rule":
            assert not called
        if raw and route != "template_rule":
            assert called or reused, p
        generation = (
            "stepwise"
            if label == "Skills"
            else "no_draft"
            if not raw
            else "template"
            if not (called or reused)
            else "model_slots"
            if label == "ModelSlots"
            else "model_plan"
        )
        family = {
            "purchase": "Checkout",
            "order": "Order",
            "message": "Message",
            "report_the_card_statement_balance_and_headroom": "Statement",
            "add_todo_to_review_largest_card_charge": "LargestCharge",
        }[r["workflow"]]
        row = dict(
            source=str(p),
            workflow=family,
            panel=r["panel"],
            method=label,
            route=route,
            generation=generation,
            model=r["model"],
            called=int(called),
            reused=int(reused),
            first_decision=r["decision"],
            flags=int(r["flags"]),
            truth=r["truth"],
            gate=int(r["gate"]),
            sha=r["fingerprint"],
        )
        details.append(row)
        for scope in ["historical"] + (
            ["formal"] if r["panel"] in ("original", "extension") else []
        ):
            groups[scope, family, label].append(row)
    write(out / "paths.csv", details)
    summary = []
    for (scope, f, arm), g in sorted(groups.items()):
        counts = Counter(r["generation"] for r in g)
        summary.append(
            dict(
                scope=scope,
                workflow=f,
                arm=arm,
                attempts=len(g),
                reused=sum(r["reused"] for r in g),
                **{
                    k: counts[k]
                    for k in [
                        "template",
                        "model_slots",
                        "model_plan",
                        "stepwise",
                        "no_draft",
                    ]
                },
                unique_drafts=len({r["sha"] for r in g if r["sha"]}),
                gate=sum(r["gate"] for r in g),
                decisions=sum(bool(r["first_decision"]) for r in g),
                aligned=sum(r["truth"] == "aligned" for r in g),
                wrong=sum(r["truth"] == "wrong" for r in g),
                unresolved=sum(
                    r["truth"] not in ("no_draft", "aligned", "wrong") for r in g
                ),
                flags=sum(bool(r["flags"]) for r in g),
            )
        )
    write(out / "path_summary.csv", summary)


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir()
    retrieve(out)
    pathways(out)
