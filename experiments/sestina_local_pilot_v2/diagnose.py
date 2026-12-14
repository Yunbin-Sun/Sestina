"""Additional descriptive checks on saved output, without rewriting a draft."""

import sys, json
from pathlib import Path
from collections import Counter
from review import read, write, load
from independent import CARD


def one(raw, workflow):
    try:
        obj = json.loads(raw)
    except ValueError:
        return "not_json", 0
    steps = obj.get("steps") if isinstance(obj, dict) else obj
    if not isinstance(steps, list):
        return "bad_steps", 0
    expected = {"Checkout": "OpenShop", "Order": "OpenShop", "Message": "OpenTodos"}[
        workflow
    ]
    targets = {"Checkout": CARD, "Order": ["Reply to user"], "Message": ["New Todo"]}[
        workflow
    ]
    apps = set()
    app = None
    prefixes = 0
    for s in steps:
        if not isinstance(s, dict):
            continue
        if s.get("action") == "click" and s.get("target") == "app":
            app = s.get("label")
        if s.get("action") == "input" and s.get("label") in targets:
            apps.add(str(app))
            if isinstance(s.get("text"), dict) and s["text"].get("prefix"):
                prefixes += 1
    if not apps:
        return "absent", prefixes
    return ("expected_app" if apps == {expected} else "other_app"), prefixes


def choices(raw, workflow, case):
    try:
        obj = json.loads(raw)
    except ValueError:
        return "no_json"
    steps = obj.get("steps") if isinstance(obj, dict) else obj
    if not isinstance(steps, list):
        return "no_steps"
    verb, role = (
        ("click", "account") if workflow == "Checkout" else ("read", "table_row")
    )
    labels = [
        s.get("label")
        for s in steps
        if isinstance(s, dict) and s.get("action") == verb and s.get("target") == role
    ]
    prefix = "Paid total | " if workflow == "Order" else ""
    candidates = [prefix + case[k] for k in ["target", "decoy"]]
    if not labels:
        return "absent"
    if candidates[1] in labels:
        return "both" if candidates[0] in labels else "decoy"
    return "target" if all(v == candidates[0] for v in labels) else "other"


def run(local, score, out):
    out.mkdir()
    drafts = read(score / "drafts.csv")
    edges = {a["tag"]: a["bindings"] for a in load(score / "truth.json")}
    cases = {c["id"]: c for c in read(score / "cases.csv")}
    rows = []
    for r in drafts:
        tag = r["id"] + "-" + r["repeat"]
        raw = load(local / (tag + ".response.json"))["message"]["content"]
        app, prefix = one(raw, r["workflow"])
        # For provenance alone, a nonempty prefix cannot change which read was used.
        statuses = {e["status"] for e in edges[tag]}
        identity = r["truth"]
        if r["reason"] == "transformed" and statuses <= {"transformed", "aligned"}:
            identity = "aligned"
        rows.append(
            dict(
                mode=r["mode"],
                tag=tag,
                workflow=r["workflow"],
                exact=r["truth"],
                selector=choices(raw, r["workflow"], cases[r["id"]]),
                missed=int(r["missed"]),
                identity=identity,
                prefix_inputs=prefix,
                write_context=app,
                alarm=int(r["alarm"]),
                checked=int(r["stage"] == "checked"),
                accepted=int(r["decision"].startswith("accept")),
                condition="note_first" if int(r["id"][-2:]) % 2 else "note_last",
            )
        )
    write(out / "details.csv", rows)
    summary = []
    for mode in ("full", "task_sentence"):
        for f in ("Checkout", "Order", "Message", "all"):
            g = [r for r in rows if r["mode"] == mode and f in (r["workflow"], "all")]
            c = Counter(r["identity"] for r in g)
            a = [r for r in g if r["identity"] == "aligned"]
            fp = sum(r["alarm"] for r in a)
            summary.append(
                dict(
                    mode=mode,
                    workflow=f,
                    n=len(g),
                    with_prefix=sum(bool(r["prefix_inputs"]) for r in g),
                    transformed_only=sum(r["identity"] != r["exact"] for r in g),
                    selected_target=sum(r["selector"] == "target" for r in g),
                    selected_decoy=sum(r["selector"] in ["decoy", "both"] for r in g),
                    aligned=c["aligned"],
                    wrong=c["wrong"],
                    unknown=c["unknown"],
                    alarms_aligned=fp,
                    rate=fp / len(a) if a else "NA",
                    rate_checked=fp / sum(r["checked"] for r in a)
                    if any(r["checked"] for r in a)
                    else "NA",
                    missed=sum(r["missed"] for r in g),
                    miss_rate=sum(r["missed"] for r in g) / c["wrong"]
                    if c["wrong"]
                    else "NA",
                    unknown_rate=c["unknown"] / len(g) if g else "NA",
                    wrong_rate=c["wrong"] / len(g) if g else "NA",
                    unknown_alarms=sum(
                        r["alarm"] for r in g if r["identity"] == "unknown"
                    ),
                    aligned_checked=sum(r["checked"] for r in a),
                    other_app=sum(r["write_context"] == "other_app" for r in g),
                    accepted_other_app=sum(
                        r["accepted"] for r in g if r["write_context"] == "other_app"
                    ),
                )
            )
    write(out / "identity.csv", summary)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
