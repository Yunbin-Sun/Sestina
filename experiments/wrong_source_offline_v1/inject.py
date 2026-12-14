"""Enumerate from archived producer evidence, never from validator outcomes on edits."""

import copy
import json

from archive_input import CARD, MSG, ORDER, TABLE, canon, digest

SEED = 7102


def label(plan, s):
    value = s["inputs"]["label"]
    return plan["slots"][value["slot"]]["value"] if isinstance(value, dict) else value


def mandatory(steps, sink):
    deps = {}
    for s in steps:
        assert not s.get("cases")
        ds = set(s.get("after", []))
        for port, x in s.get("inputs", {}).items():
            if s is sink and port == "text":
                continue
            if isinstance(x, dict) and "ref" in x:
                ds.add(x["ref"][0])
        deps[s["id"]] = ds
    seen = set()
    todo = list(deps[sink["id"]])
    while todo:
        node = todo.pop()
        if node not in seen:
            seen.add(node)
            todo.extend(deps[node])
    return seen


def options(r, plan):
    family = r["family"]
    acts = {a["step_id"]: a for a in r["acts"]}
    steps = plan["steps"]
    reads = {
        s["id"]: (i, s)
        for i, s in enumerate(steps)
        if s["action"] == "read"
        and s["role"] == "table_row"
        and s["outputs"].get("value", {}).get("type") == "text"
    }
    choices = []
    transfers = 0
    for i, s in enumerate(steps):
        x = s.get("inputs", {}).get("text")
        if s["action"] != "input" or not isinstance(x, dict) or "ref" not in x:
            continue
        src, port = x["ref"]
        assert src in reads and port == "value"
        transfers += 1
        j, producer = reads[src]
        old = label(plan, producer)
        sink = s["id"]
        original = acts[src]
        end = acts[sink]["sequence"]
        assert original["sequence"] < end
        if family in (TABLE, CARD):
            ancestors = mandatory(steps, s)
            for q, (k, step) in reads.items():
                if q not in acts or acts[q]["sequence"] >= end or label(plan, step) == old:
                    continue
                if acts[q]["outputs"]["value"] == original["outputs"]["value"]:
                    continue
                choices.append(
                    {
                        "path": ["steps", i, "inputs", "text", "ref", 0],
                        "old": src,
                        "new": q,
                        "sink": sink,
                        "strict": {src, q} <= ancestors,
                        "declared_first": max(j, k) < i,
                    }
                )
        else:
            assert family in (ORDER, MSG)
            key = producer["inputs"]["label"]
            path = (
                ["slots", key["slot"], "value"] if isinstance(key, dict) else ["steps", j, "inputs", "label"]
            )
            for c in original["before"]["controls"]:
                if c["role"] != "table_row" or c["label"] == old or not isinstance(c["value"], str):
                    continue
                if family == ORDER and not c["label"].startswith("Paid total | "):
                    continue
                if c["value"] != original["outputs"]["value"]:
                    choices.append(
                        {
                            "path": path,
                            "old": old,
                            "new": c["label"],
                            "sink": sink,
                            "strict": False,
                            "declared_first": j < i,
                        }
                    )
    return transfers, choices


def choose(r):
    p = json.loads(r["raw"])
    pid = digest(canon(p))
    transfers, choices = options(r, p)
    strict = [x for x in choices if x["strict"]]
    if not choices:
        return pid, None, "no_direct_transfer" if not transfers else "no_alternative"

    def score(c):
        return digest(canon([SEED, r["family"], pid, c["path"], c["new"]]))

    c = min(strict or choices, key=score)
    return (
        pid,
        dict(
            **c,
            eligible=len(choices),
            strict_options=len(strict),
            any_declared_first=any(x["declared_first"] for x in choices),
            rank_sha256=score(c),
        ),
        "",
    )


def apply(p, c):
    out = copy.deepcopy(p)
    parent = out
    for k in c["path"][:-1]:
        parent = parent[k]
    key = c["path"][-1]
    assert parent[key] == c["old"] != c["new"]
    parent[key] = c["new"]
    return out
