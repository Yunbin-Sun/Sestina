"""No requests. Only parser-positive blocked drafts use a new real browser execution."""

from dataclasses import asdict

from local import D, M, R, batch, events, get, panel, put, sha

from tgvp.delivery_assessment import assess_delivery
from tgvp.kbs_plans import _encode
from tgvp.kbs_react import KBSMiniWoBSession
from tgvp.miniwob_env import Control, PageView, PointerControl, catalog_screen
from tgvp.native_task_catalog import screen_sha256
from tgvp.plan_adaptation import execute_interpreted_plan, interpret_plan
from tgvp.plan_dsl import WORKFLOW_DSL_VERSION


def replay():
    screens = get(D / "E2b_screens.json")
    refs = {
        r["instance_id"]: {
            "checkbox_targets": [
                e["target"]["label"]
                for e in r["routes"]["primary"]["events"]
                if e["role"] == "target_checkbox"
            ]
        }
        for c in ["main", "replication"]
        for r in get(M / c / "screening.json")["rows"]
        if r["status"] == "verified" and r["task"].startswith("click")
    }
    base = R / "mini"
    base.mkdir(exist_ok=True)
    sess = None
    try:
        for taskid, r in sorted(panel().items()):
            task = r["task"]
            pg = screens[taskid]["page"]
            page = PageView(
                0,
                pg["instruction"],
                tuple(
                    PointerControl(**(c | {"center": tuple(c["center"])}))
                    if "center" in c
                    else Control(**c)
                    for c in pg["controls"]
                ),
            )

            def parse(raw, task=task, page=page):
                return interpret_plan(
                    raw,
                    format="dsl",
                    task=task,
                    first_page=page,
                    dsl_version=WORKFLOW_DSL_VERSION,
                )

            def judge(p, actions, stop, terminal, task=task, page=page, taskid=taskid):
                g = _encode(p)
                a = assess_delivery(
                    task,
                    page,
                    g.graph,
                    g.issue,
                    g.issue_evidence,
                    [{"action": a, "seq": i + 1} for i, a in enumerate(actions)],
                    {"stop": stop, "seq": len(actions) + 1},
                    {"terminal": terminal},
                    refs.get(taskid, {}),
                )
                return {
                    "risk": {"error": 1, "correct": 0, "unknown": None}[a["verdict"]],
                    "reason": a["reason"],
                }

            for model in ["M2", "P3a"]:
                for j in range(20):
                    f = batch(model) / f"{taskid}__tgvp__{j:04}"
                    outfile = base / (model + "_" + f.name + ".json")
                    if outfile.exists():
                        continue
                    e = events(f)

                    def item(k, e=e):
                        return next((a for a in e if a["kind"] == k), {})

                    result = get(f / "result.json")
                    assert (
                        result["effective_episode_max_time_s"] == 120
                        and item("reset")["first_screen_sha256"]
                        == r["first_screen_sha256"]
                    )
                    raw = item("first_draft").get("raw", "")
                    v = item("validation")
                    codes = [
                        i["code"]
                        for i in v.get("issues", [])
                        if i["severity"] == "error"
                    ]
                    full = {
                        "delivered": int(result["delivered"]),
                        "native_success": result["native_success"],
                        "stop": result["stop_reason"],
                        "risk": 0,
                        "reason": "undelivered",
                        "actions": result["steps"],
                    }
                    if full["delivered"]:
                        final = item("delivered_plan")["raw"]
                        acts = [a for a in e if a["kind"] == "action"]
                        assert len(acts) == full["actions"] and all(
                            a["before"]["instruction"] == page.instruction for a in acts
                        )
                        full.update(
                            judge(
                                parse(final),
                                acts,
                                item("execution_stop"),
                                result.get("terminal"),
                            )
                        )
                    ev = {}
                    if not v:
                        assert not raw and not full["delivered"]
                        direct = full
                        source = "no_draft"
                    elif v["decision"].startswith("accept"):
                        assert (
                            full["delivered"] and final == raw and not item("revision")
                        )
                        direct = full
                        source = "same_archive"
                    else:
                        p = parse(raw)
                        if p.candidate is None:
                            direct = {
                                "delivered": 0,
                                "native_success": 0,
                                "stop": "interpretation_failed",
                                "risk": 0,
                                "reason": p.issue.code,
                                "actions": 0,
                            }
                            source = "non_executable"
                        else:
                            source = "chrome"
                            if not sess or sess.task != task:
                                if sess:
                                    sess.close()
                                sess = KBSMiniWoBSession(task, data_mode="test")
                            first = sess.reset(r["seed"])
                            assert (
                                first == page
                                and screen_sha256(catalog_screen(task, first))
                                == r["first_screen_sha256"]
                            )
                            # Initial reset starts the clock. Re-arm the same native timeout from core.ept0.
                            sess._env.instance.driver.execute_script("""core.EPISODE_MAX_TIME=120000;
       clearTimeout(core.EP_TIMER);
       core.EP_TIMER=setTimeout(()=>core.endEpisode(-1,false,'timed out'),Math.max(0,core.ept0+120000-Date.now()));""")
                            x = execute_interpreted_plan(sess, p)
                            end = x.terminal or sess.terminal()
                            ev = {
                                "terminal": asdict(end) if end else None,
                                "actions": [asdict(a) for a in x.events],
                                "stop": asdict(x.stop),
                                "versions": sess.versions,
                                "screen": r["first_screen_sha256"],
                            }
                            direct = dict(
                                delivered=1,
                                native_success=int(bool(end and end.complete_success)),
                                stop=x.stop.code,
                                actions=len(x.events),
                                **judge(p, ev["actions"], ev["stop"], ev["terminal"]),
                            )
                    put(
                        outfile,
                        {
                            "model": model,
                            "instance": taskid,
                            "seed": r["seed"],
                            "repeat": j + 1,
                            "route": r["routing"]["assignment"],
                            "v1": v.get("decision", ""),
                            "errors": "|".join(codes),
                            "draft_sha256": sha(raw) if raw else "",
                            "source": source,
                            "full": full,
                            "direct": direct,
                            "evidence": ev,
                        },
                    )
            print(taskid, flush=True)
    finally:
        if sess:
            sess.close()


if __name__ == "__main__":
    replay()
