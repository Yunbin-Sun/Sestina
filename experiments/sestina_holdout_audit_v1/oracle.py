"""Static, independent source identity check. No validator, delivery or diagnostic input."""

import json, re, hashlib
from collections import defaultdict

TABLE = "read-table-2"
CORE = [TABLE, "purchase", "order", "message"]
CHARGE = "add_todo_to_review_largest_card_charge"
REPORT = "report_the_card_statement_balance_and_headroom"
CARD = ["Card Number", "Expiry (MM/YY)", "CVV", "Name on Card"]


def digest(x):
    return hashlib.sha256(x.encode()).hexdigest()


def parse(raw):
    try:
        obj = json.loads(raw)
        return (
            obj,
            digest(
                json.dumps(
                    obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                )
            ),
            "json",
        )
    except ValueError:
        m = re.fullmatch(r"\s*```(?:json)?\s*(\{.*\})\s*```\s*", raw, re.S | re.I)
        if m:
            try:
                return json.loads(m[1]), digest(raw), "fenced"
            except ValueError:
                pass
        return None, digest(raw) if raw else "", "unparsed" if raw else "absent"


def expected(f, t, goal, screens, messages):
    parts = re.findall("'([^']+)'", goal)
    if f == TABLE:
        controls = screens[t]["page"]["controls"]
        rows = {c["label"]: c["value"] for c in controls if c["role"] == "table_row"}
        want = {
            c["label"]: c["label"]
            for c in controls
            if c["role"] == "table_answer_field"
        }
        assert set(want) <= set(rows) and len(want) == 2
        return want, rows, None
    if f == "purchase" and "Pay with the card '" in goal:
        return (
            {c: c for c in CARD},
            {},
            ("account", goal.split("Pay with the card '")[1].split("'")[0]),
        )
    if f == "order" and "order containing '" in goal:
        return (
            {"Reply to user": "Paid total | " + parts[0]},
            {},
            ("shop_view", "Orders"),
        )
    if f == "message" and goal:
        task = messages[t]
        assert goal == task["goal"] and parts == [
            task["contact"],
            task["messages"][1]["time"],
        ]
        return (
            {"New Todo": parts[1]},
            {v["time"]: v["body"] for v in task["messages"]},
            ("conversation", parts[0]),
        )
    if f in (CHARGE, REPORT) and parts:
        return (
            (
                {"New Todo": "Largest Card debit"}
                if f == CHARGE
                else {
                    "Type a message": "Statement balance",
                    "New Todo": "Available to spend",
                }
            ),
            {},
            ("account", parts[0]),
        )
    return {}, {}, None


def trace(f, t, goal, plan, screens, messages):
    if f not in CORE + [CHARGE, REPORT]:
        return "outside", []
    if isinstance(plan, list):
        plan = {"steps": plan}
    if not isinstance(plan, dict):
        return "unparsed", []
    steps = plan.get("steps", plan.get("actions", plan.get("plan")))
    if not isinstance(steps, list) or not all(isinstance(s, dict) for s in steps):
        return "schema", []
    want, rows, record = expected(f, t, goal, screens, messages)
    if not want:
        return "no_goal", []
    byid = defaultdict(list)
    saved = defaultdict(list)
    for i, s in enumerate(steps):
        for d, k in [(byid, "id"), (saved, "save_as")]:
            if isinstance(s.get(k), str):
                d[s[k]].append(i)

    def inputs(s):
        x = s.get("inputs", s)
        return x if isinstance(x, dict) else {}

    def role(s):
        return s.get("role", s.get("target"))

    def resolve(x):
        slots = plan.get("slots")
        if (
            isinstance(x, dict)
            and isinstance(x.get("slot"), str)
            and isinstance(slots, dict)
        ):
            entry = slots.get(x["slot"])
            if isinstance(entry, dict):
                return entry.get("value")
        if (
            isinstance(x, dict)
            and x.get("op") == "concat"
            and isinstance(x.get("args"), list)
            and len(x["args"]) == 2
        ):
            args = [resolve(a) for a in x["args"]]
            if all(isinstance(a, str) for a in args):
                return "".join(args)
        return x

    def label(s):
        x = resolve(inputs(s).get("label"))
        return x if isinstance(x, str) else ""

    def link(x, port):
        if port == "page" and isinstance(x, str) and len(saved.get(x, [])) == 1:
            return saved[x][0]
        if not isinstance(x, dict):
            return None
        ref = x.get("ref")
        if (
            isinstance(ref, list)
            and len(ref) == 2
            and ref[1] == port
            and isinstance(ref[0], str)
        ):
            options = byid.get(ref[0], [])
        elif port == "value" and isinstance(x.get("from"), str):
            options = saved.get(x["from"], [])
        else:
            return None
        return options[0] if len(options) == 1 else None

    def context(j):
        if record is None:
            return "ok"
        r, value = record
        if "save_as" in steps[j] and "page" not in inputs(steps[j]):
            matches = [
                label(s)
                for s in steps[:j]
                if role(s) == r and s.get("action") == "click"
            ]
            return (
                ("ok" if matches[0] == value else "other")
                if len(matches) == 1
                else "unknown"
            )
        visited = set()
        while j is not None and j not in visited:
            visited.add(j)
            s = steps[j]
            if role(s) == r and s.get("action") == "click" and label(s):
                return "ok" if label(s) == value else "other"
            j = link(inputs(s).get("page"), "page")
        return "unknown"

    evidence = []
    covered = set()
    for i, s in enumerate(steps):
        if s.get("action") != "input":
            continue
        dest = label(s)
        if f == "purchase" and dest in ["Full Name", "Shipping Address"]:
            continue
        target = want.get(dest)
        x = resolve(inputs(s).get("text"))
        if (
            isinstance(x, dict)
            and x.get("op") == "concat"
            and isinstance(x.get("args"), list)
        ):
            args = [
                a
                for a in x["args"]
                if a != ""
                and not (f in [CHARGE, REPORT] and isinstance(resolve(a), str))
            ]
            if len(args) == 1:
                x = args[0]
        j = link(x, "value")
        src = steps[j] if j is not None else {}
        actual = label(src)
        ctx = context(j) if src else "unknown"
        if not target or role(s) != ("table_answer_field" if f == TABLE else "field"):
            status = "invalid_target"
        elif isinstance(x, str):
            other = any(v == x and k != target for k, v in rows.items())
            status = (
                "literal_other_value"
                if other
                else "literal_equal"
                if rows.get(target) == x
                else "literal_unresolved"
            )
        elif (
            not src
            or src.get("action") != "read"
            or role(src) != "table_row"
            or not actual
        ):
            status = "unresolved_ref"
        elif rows and actual not in rows or f == "purchase" and actual not in CARD:
            status = "unknown_row"
        elif actual != target or ctx == "other":
            status = "wrong"
        elif ctx == "unknown":
            status = "unknown_context"
        else:
            status = "aligned"
            covered.add(dest)
        # Output only field identities for tables, no card values or personal info.
        evidence.append(
            dict(
                index=i,
                producer=j,
                status=status,
                context=ctx,
                expected=target if f == TABLE else digest(target or ""),
                actual=actual if f == TABLE and actual in rows else digest(actual),
            )
        )
    if any(e["status"] == "wrong" for e in evidence):
        return "wrong", evidence
    if not evidence:
        return "no_input", []
    if covered == set(want) and all(e["status"] == "aligned" for e in evidence):
        return "aligned", evidence
    return "partial" if covered else "unresolved", evidence
