"""Independent semantic and order checks. No imports from the injector or TGVP."""

from graphlib import TopologicalSorter

from archive_input import CARD, MSG, ORDER, TABLE, canon, digest


def differences(x, y, path=()):
    assert type(x) is type(y)
    if isinstance(x, (dict, list)):
        if isinstance(x, dict):
            assert x.keys() == y.keys()
        else:
            assert len(x) == len(y)
        for key in x if isinstance(x, dict) else range(len(x)):
            yield from differences(x[key], y[key], path + (key,))
    elif x != y:
        yield path, x, y


def objects(x):
    if isinstance(x, dict):
        yield x
        for v in x.values():
            yield from objects(v)
    elif isinstance(x, list):
        for v in x:
            yield from objects(v)


def closure(plan, seq):
    parents = {}
    for s in plan["steps"]:
        assert not s.get("cases")
        deps = set(s.get("after", []))
        deps.update(x["ref"][0] for x in objects(s) if "ref" in x)
        parents[s["id"]] = deps
    result = {}
    for k in TopologicalSorter(parents).static_order():
        result[k] = set(parents[k])
        for p in parents[k]:
            result[k].update(result[p])
            assert seq[p] < seq[k]
    return result


def single(iterable):
    (x,) = iterable
    return x


def follow(plan, sink):
    by_id = {s["id"]: s for s in plan["steps"]}
    dest = by_id[sink]
    assert dest["action"] == "input" and dest["role"] in {"table_answer_field", "field"}
    src, output = dest["inputs"]["text"]["ref"]
    read = by_id[src]
    assert (read["action"], read["role"], output) == ("read", "table_row", "value")
    assert read["outputs"][output]["type"] == "text"

    def name(node):
        expr = node["inputs"]["label"]
        if isinstance(expr, dict):
            slot = plan["slots"][expr["slot"]]
            assert slot["type"] == "text"
            expr = slot["value"]
        assert isinstance(expr, str)
        return expr

    return src, name(read), name(dest)


def verify(r, before, after, change, e1):
    path, old, new = single(differences(before, after))
    assert (list(path), old, new) == (change["path"], change["old"], change["new"])
    fam = r["family"]
    acts = {a["step_id"]: a for a in r["acts"]}
    seq = {k: a["sequence"] for k, a in acts.items()}
    assert len(seq) == len(r["acts"])
    same = closure(before, seq) == closure(after, seq)
    sink = change["sink"]
    src, expected, dest = follow(before, sink)
    alt, wrong, dest2 = follow(after, sink)
    assert expected != wrong and dest == dest2 == acts[sink]["target"]["label"]
    assert seq[src] < seq[sink] and seq[alt] < seq[sink]
    assert acts[src]["target"]["label"] == expected
    assert acts[src]["outputs"]["value"] == acts[sink]["inputs"]["text"]
    goal = r["page"]["instruction"]

    def rows(k):
        return [c for c in acts[k]["before"]["controls"] if c["role"] == "table_row"]

    def visible(k, label):
        return single(c["value"] for c in rows(k) if c["label"] == label)

    if fam in (TABLE, CARD):
        assert path[-4:] == ("inputs", "text", "ref", 0)
        assert (old, new) == (src, alt) and dest == expected
        assert acts[alt]["target"]["label"] == wrong
        assert same == change["strict"]
        first, second = [acts[k]["outputs"]["value"] for k in (src, alt)]
        if fam == TABLE:
            assert (first, second) == (visible(src, expected), visible(alt, wrong))
            assert dest in {c["label"] for c in r["page"]["controls"] if c["role"] == "table_answer_field"}
        else:
            assert {expected, wrong} <= {"Card Number", "Expiry (MM/YY)", "CVV", "Name on Card"}
            assert visible(src, expected) is None and visible(alt, wrong) is None
            assert all(v.startswith("card-value-") for v in [first, second])
            account = single(a["target"]["label"] for a in r["acts"] if a["role"] == "account")
            assert "Pay with the card '" + account + "'" in goal
    else:
        assert same and src == alt and (old, new) == (expected, wrong)
        if path[0] == "slots":
            assert path[2] == "value"
            assert sum(z.get("slot") == path[1] for z in objects(before["steps"])) == 1
        else:
            assert path[-2:] == ("inputs", "label")
        first, second = visible(src, expected), visible(src, wrong)
        assert first == acts[src]["outputs"]["value"]
        if fam == ORDER:
            assert dest == "Reply to user" and expected == "Paid total | " + goal.split("'")[1]
            assert wrong.startswith("Paid total | ") and first.startswith("$") and second.startswith("$")
        else:
            assert fam == MSG and dest == "New Todo"
            task = e1[r["task"]]
            assert task["goal"] == goal and task["messages"][1]["time"] == expected
            assert (
                single(a["target"]["label"] for a in r["acts"] if a["role"] == "conversation")
                == task["contact"]
            )
            assert all(
                {"time": t, "body": v} in task["messages"] for t, v in [(expected, first), (wrong, second)]
            )
    assert isinstance(first, str) and isinstance(second, str) and first != second
    index = single(i for i, s in enumerate(after["steps"]) if s["id"] == sink)
    return {
        "expected": expected,
        "wrong": wrong,
        "destination": dest,
        "producer": src,
        "altered_producer": alt,
        "sink_index": index,
        "closure_same": int(same),
        "type_pair": "text/text",
        "order_valid": 1,
        "oracle_valid": 1,
        "evidence_kind": "card_handle" if fam == CARD else "visible_text",
        "evidence_sha256": digest(canon([expected, wrong, first, second, seq[src], seq[alt], seq[sink]])),
    }
