"""Independent replay of verdicts and terminal counts with sanitized browser evidence."""

import re
from hashlib import sha256

from stats_io import D, get
from tgvp.openapps import SPECS

from tgvp.delivery_assessment import assess_delivery
from tgvp.kbs_openapps_validation import validate
from tgvp.miniwob_env import NATIVE_ACTION_PORTS, Control, PageView, PointerControl
from tgvp.plan_adaptation import interpret_plan
from tgvp.plan_dsl import WORKFLOW_DSL_VERSION
from tgvp.plan_structure import encode_structure_candidate
from tgvp.port_validation import PORT_VALIDATOR_VERSION, validate_port_plan


def digest(s):
    return sha256(s.encode()).hexdigest()


def page(pg):
    return PageView(
        0,
        pg["instruction"],
        tuple(
            PointerControl(**(c | {"center": tuple(c["center"])}))
            if "center" in c
            else Control(**c)
            for c in pg["controls"]
        ),
    )


def export():
    from local import A, M, R, batch, events, put
    from local import get as read

    refs = {
        r["instance_id"]: {
            "checkbox_targets": [
                e["target"]["label"]
                for e in r["routes"]["primary"]["events"]
                if e["role"] == "target_checkbox"
            ]
        }
        for c in ["main", "replication"]
        for r in read(M / c / "screening.json")["rows"]
        if r["status"] == "verified" and r["task"].startswith("click")
    }

    def bundle(raw, acts, stop, term):
        # Keep only assessment inputs, omit journal metadata and timing.
        actions = [
            {
                k: a[k]
                for k in (
                    "action",
                    "role",
                    "step_id",
                    "source_step",
                    "dispatched",
                    "target",
                    "before",
                )
            }
            for a in acts
        ]
        return {
            "raw": raw,
            "actions": actions,
            "stop": {k: stop[k] for k in ("code", "step_id", "detail")},
            "terminal": {
                k: term[k] for k in ("raw_reward", "reason", "complete_success")
            }
            if term
            else None,
        }

    traces = {}
    for r in get("E1b_evidence.json"):
        t, m, j = r["instance"], r["model"], r["repeat"]
        f = batch(m) / f"{t}__tgvp__{j - 1:04}"
        es = events(f)
        result = read(f / "result.json")
        raw = next((e["raw"] for e in es if e["kind"] == "first_draft"), "")
        z = {"raw": raw}
        if r["source"] == "chrome":
            b = read(R / "mini" / (m + "_" + f.name + ".json"))["evidence"]
            z["direct"] = bundle(raw, b["actions"], b["stop"], b["terminal"])
        if r["full_delivered"]:
            z["full"] = bundle(
                next(e["raw"] for e in es if e["kind"] == "delivered_plan"),
                [e for e in es if e["kind"] == "action"],
                next(e for e in es if e["kind"] == "execution_stop"),
                result["terminal"],
            )
        traces[f"{m}/{t}/{j}"] = z
    put(D / "E1b_traces.json", {"traces": traces, "refs": refs})
    drafts = {
        (x["task"], x["repeat"]): x["raw"]
        for x in read(A / "kbs_rev1/inputs/fences.json")
        if x["model"] == "M5" and x["panel"] == "all36" and x["stage"] == 1
    }
    data = {}
    for f in sorted((R / "oa_logs").glob("*.json")):
        x = read(f)
        r = x["row"]
        k = r["start"], r["repeat"]
        data[f"{k[0]}/{k[1]}"] = {
            "raw": drafts[k],
            "first": x["actions"][0]["before"],
            "actions": [(a["step_id"], a["action"], a["role"]) for a in x["actions"]],
            "initial": x["initial"],
            "terminal": x["terminal"],
            "score": x["score"],
            "revision": x["revision"],
        }
    put(D / "E1a_traces.json", data)


def verify():
    traces = get("E1a_traces.json")
    assert len(traces) == 60
    for r in get("E1a_evidence.json")["real"]:
        x = traces[f"{r['start']}/{r['repeat']}"]
        assert x["revision"] == "171e002c65e078405ade1dde2e4ad93243a56309"
        body = re.fullmatch(
            r"\s*```(?:json)?[ \t]*\r?\n(.*?)\r?\n[ \t]*```\s*",
            x["raw"],
            re.IGNORECASE | re.DOTALL,
        )[1]
        assert (
            digest(x["raw"]) == r["draft_sha256"] and digest(body) == r["body_sha256"]
        )
        plan, _, v = validate(body, page(x["first"]), SPECS)
        assert (
            v.decision == r["validation_decision"]
            and len(x["actions"]) == r["actions_taken"]
        )
        assert [(s.id, s.action, s.role) for s in plan.steps] == list(
            map(tuple, x["actions"])
        )
        score = x["score"]
        assert (
            score["exact_score"]
            == x["terminal"]["complete_success"]
            == r["native_success"]
            == score["upstream_reward"]
        )
        assert (
            x["initial"]["start_reward"] == 0
            and score["final_count"] == score["initial_count"] + 1
            and score["new_rows"][0]["done"] == 0
        )
    evidence = get("E1b_traces.json")
    screens = get("E2b_screens.json")
    assert len(evidence["traces"]) == 1600
    for r in get("E1b_evidence.json"):
        t, m, j = r["instance"], r["model"], r["repeat"]
        x = evidence["traces"][f"{m}/{t}/{j}"]
        raw = x["raw"]
        task = screens[t]["task"]
        first = page(screens[t]["page"])
        if not raw:
            assert r["source"] == "no_draft" and not r["full_delivered"]
            continue
        assert digest(raw) == r["draft_sha256"]

        def encode(body, task=task):
            return encode_structure_candidate(
                body,
                dsl_version=WORKFLOW_DSL_VERSION,
                action_specs=NATIVE_ACTION_PORTS[task],
            )

        valid = validate_port_plan(
            encode(raw), task=task, first_screen=first, version=PORT_VALIDATOR_VERSION
        )
        assert (
            valid.decision == r["v1"]
            and "|".join(i.code for i in valid.issues if i.severity == "error")
            == r["errors"]
        )
        parsed = interpret_plan(
            raw,
            format="dsl",
            task=task,
            first_page=first,
            dsl_version=WORKFLOW_DSL_VERSION,
        )
        assert (parsed.candidate is None) == (r["source"] == "non_executable")
        if r["source"] == "same_archive":
            assert x["full"]["raw"] == raw
        for side in ["full", "direct"]:
            b = x.get("full" if r["source"] == "same_archive" else side)
            assert bool(b) == bool(r[side + "_delivered"])
            if not b:
                continue
            if side == "direct":
                assert b["raw"] == raw
            g = encode(b["raw"])
            actions = [{"action": a, "seq": i + 1} for i, a in enumerate(b["actions"])]
            assert (
                len(actions) == r[side + "_actions"]
                and b["stop"]["code"] == r[side + "_stop"]
            )
            a = assess_delivery(
                task,
                first,
                g.graph,
                g.issue,
                g.issue_evidence,
                actions,
                {"stop": b["stop"], "seq": len(actions) + 1},
                {"terminal": b["terminal"]},
                evidence["refs"].get(t, {}),
            )
            assert {"error": 1, "correct": 0, "unknown": None}[a["verdict"]] == r[
                side + "_risk"
            ] and a["reason"] == r[side + "_reason"]
            assert (
                int(bool(b["terminal"] and b["terminal"]["complete_success"]))
                == r[side + "_native_success"]
            )


if __name__ == "__main__":
    export()
    verify()
