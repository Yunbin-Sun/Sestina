"""Offline source audit of saved original drafts. No generation functions called."""

from pathlib import Path
import json, sys, hashlib
from collections import Counter
from dataclasses import asdict
from tgvp.kbs_openapps_session import KBSTransferSession, TransferSession
from tgvp.kbs_openapps_validation import validate
from tgvp.kbs_openapps_intent import public_intent
from tgvp.miniwob_env import PageView, Control
from openapps_planning import compile_free
from panel import define, sha
from generate import schedule, MODEL
from independent import evaluate
from review import write, load, verify

D = Path(__file__).resolve().parent


def screen(public):
    first = public["first_screen"]
    assert first["path"] == "/"
    return PageView(
        0,
        public["instruction"],
        tuple(Control(i + 1, **c) for i, c in enumerate(first["controls"])),
    )


def check(raw, public, f, mode):
    specs = (KBSTransferSession if f == "Message" else TransferSession).specs
    assert [(x["action"], x["role"]) for x in public["actions"]] == list(specs)
    view = screen(public)
    declared = None
    if mode == "task_sentence":
        (sentence,) = [
            line
            for line in view.instruction.splitlines()
            if not line.startswith("The earlier request about the ")
        ]
        declared = public_intent(sentence)
        assert declared
    try:
        adapted = json.dumps(compile_free(raw, specs=specs), ensure_ascii=False)
    except (
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        RecursionError,
    ) as e:
        return "adaptation_failed", [], [], type(e).__name__
    _, _, v = validate(adapted, view, specs, source_intent=declared)
    issues = [asdict(i) for i in v.issues]
    codes = [i["code"] for i in issues if i["severity"] == "error"]
    flagged = [
        int(i["path"].split("/")[2])
        for i in issues
        if i["code"] == "wrong_source" and i["severity"] == "error"
    ]
    if "unrecognized_instruction" in codes:
        stage = "no_intent"
    elif (
        v.decision.startswith("accept")
        or flagged
        or codes
        and all(c == "task_mismatch" for c in codes)
    ):
        stage = "checked"
    else:
        stage = "early_block"
    return stage, flagged, issues, v.decision


def measure(evidence, truth, flags):
    wrong = {e["sink"] for e in evidence if e["status"] == "wrong"}
    return dict(
        alarm=int(bool(flags)),
        wrong_fields=len(wrong),
        matched_fields=len(wrong.intersection(flags)),
        detected=int(truth == "wrong" and wrong.issubset(flags)),
        missed=int(truth == "wrong" and not wrong.issubset(flags)),
        false_alarm=int(truth == "aligned" and bool(flags)),
        unknown_alarm=int(truth == "unknown" and bool(flags)),
    )


def ratio(num, den):
    return num / den if den else "NA"


def aggregate(rows):
    n = len(rows)
    counts = Counter(r["truth"] for r in rows)
    w, a, u = map(counts.__getitem__, ("wrong", "aligned", "unknown"))
    checked = [r for r in rows if r["stage"] == "checked"]
    fp = sum(r["false_alarm"] for r in rows)
    miss = sum(r["missed"] for r in rows)
    wc = sum(r["truth"] == "wrong" for r in checked)
    ac = sum(r["truth"] == "aligned" for r in checked)
    assert w + a + u == n
    return dict(
        n=n,
        instances=len(set(r["id"] for r in rows)),
        unique_raw=len(set(r["sha256"] for r in rows)),
        unique_json=len(set(r["canonical"] for r in rows if r["canonical"])),
        any_wrong_instances=len({r["id"] for r in rows if r["truth"] == "wrong"}),
        paired_wrong=sum(
            c == 2
            for c in Counter(r["id"] for r in rows if r["truth"] == "wrong").values()
        ),
        wrong=w,
        aligned=a,
        unknown=u,
        wrong_rate=ratio(w, n),
        wrong_conditional=ratio(w, w + a),
        unknown_rate=ratio(u, n),
        detected=w - miss,
        missed=miss,
        miss_rate=ratio(miss, w),
        false_alarm=fp,
        false_alarm_rate=ratio(fp, a),
        wrong_fields=sum(r["wrong_fields"] for r in rows),
        matched_fields=sum(r["matched_fields"] for r in rows),
        unknown_alarm=sum(r["unknown_alarm"] for r in rows),
        checked=len(checked),
        wrong_checked=wc,
        aligned_checked=ac,
        miss_checked=ratio(sum(r["missed"] for r in checked), wc),
        fp_checked=ratio(sum(r["false_alarm"] for r in checked), ac),
        no_intent=sum(r["stage"] == "no_intent" for r in rows),
        adapt_failed=sum(r["stage"] == "adaptation_failed" for r in rows),
        early_block=sum(r["stage"] == "early_block" for r in rows),
        accepted=sum(r["decision"].startswith("accept") for r in rows),
    )


def run(panel, local, out, partial=False):
    verify(D / "FROZEN.sha256", D)
    verify(D / "LAUNCH.sha256", D)
    rows = []
    evidence = []
    checks = []
    cases = []
    for name, j, seed in schedule():
        f, i = name.split("-")
        x = define(f, int(i))
        pos, neg = [
            load(panel / (name + "." + kind + ".json"))
            for kind in ("positive", "negative")
        ]
        assert pos["messages"] == neg["messages"] and pos["screen_hash"] == neg[
            "screen_hash"
        ] == sha(pos["messages"])
        assert (
            pos["initial_reward"] == neg["initial_reward"] == neg["reward"] == 0
            and pos["reward"] == 1
        )
        assert (
            x["target"] != x["decoy"]
            and x["target"] in pos["goal"]
            and x["decoy"] in pos["goal"]
        )
        if not j:
            cases.append(
                dict(
                    id=name,
                    seed=x["seed"],
                    target=x["target"],
                    decoy=x["decoy"],
                    note_first=int(pos["goal"].startswith("The earlier")),
                    prompt_sha=pos["screen_hash"],
                    positive=pos["reward"],
                    negative=neg["reward"],
                    choices=pos["controls"],
                )
            )
        tag = f"{name}-{j}"
        path = local / (tag + ".response.json")
        if partial and not path.exists():
            continue
        req = load(local / (tag + ".request.json"))
        assert req["messages"] == pos["messages"] and req["model"] == MODEL
        assert req["options"] == dict(
            seed=seed, num_ctx=4096, num_predict=2048, temperature=0.7, top_p=0.9
        )
        reply = load(path)
        assert reply["model"] == MODEL and reply["done"]
        raw = reply["message"]["content"]
        truth, reason, edges = evaluate(x, raw)
        public = json.loads(req["messages"][1]["content"])
        assert public["instruction"] == pos["goal"]
        evidence.append(dict(tag=tag, truth=truth, reason=reason, bindings=edges))
        try:
            canonical = sha(json.loads(raw))
        except ValueError:
            canonical = ""
        for mode in ["full", "task_sentence"]:
            stage, flags, issues, decision = check(raw, public, f, mode)
            checks.append(
                dict(tag=tag, mode=mode, stage=stage, decision=decision, issues=issues)
            )
            rows.append(
                dict(
                    mode=mode,
                    workflow=f,
                    id=name,
                    repeat=j,
                    seed=seed,
                    reason=reason,
                    truth=truth,
                    stage=stage,
                    decision=decision,
                    flags="|".join(map(str, flags)),
                    **measure(edges, truth, flags),
                    sha256=hashlib.sha256(raw.encode()).hexdigest(),
                    canonical=canonical,
                    finish=reply["done_reason"],
                    tokens=reply["eval_count"],
                    prompt_tokens=reply["prompt_eval_count"],
                )
            )
    assert partial or len(rows) == 120
    summary = []
    instances = []
    for mode in ["full", "task_sentence"]:
        sub = [r for r in rows if r["mode"] == mode]
        for f in ["Checkout", "Order", "Message", "all"]:
            rr = [r for r in sub if f in ("all", r["workflow"])]
            summary.append(dict(mode=mode, workflow=f, **aggregate(rr)))
        for c in cases:
            rr = [r for r in sub if c["id"] == r["id"]]
            if rr:
                instances.append(dict(mode=mode, id=c["id"], **aggregate(rr)))
    out.mkdir()
    for k, v in [
        ("cases", cases),
        ("drafts", rows),
        ("summary", summary),
        ("instances", instances),
    ]:
        if v:
            write(out / (k + ".csv"), v)
    for k, v in [("truth", evidence), ("diagnostics", checks)]:
        (out / (k + ".json")).write_text(
            json.dumps(v, ensure_ascii=False, indent=1) + "\n"
        )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:4]), partial="--partial" in sys.argv)
