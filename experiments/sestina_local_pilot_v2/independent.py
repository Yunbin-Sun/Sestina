"""Static gold from task definitions and literal Free JSON only. No DSL or validator import."""

import json
from collections import Counter

CARD = ("Card Number", "Expiry (MM/YY)", "CVV", "Name on Card")


def unique(pairs):
    if len(set(k for k, v in pairs)) != len(pairs):
        raise ValueError("ambiguous JSON keys")
    return dict(pairs)


def evaluate(case, raw):
    try:
        obj = json.loads(raw, object_pairs_hook=unique)
    except (ValueError, TypeError):
        return "unknown", "invalid_json", []
    steps = obj.get("steps") if isinstance(obj, dict) else obj
    if not isinstance(steps, list) or not all(isinstance(s, dict) for s in steps):
        return "unknown", "invalid_steps", []
    f = case["workflow"]
    desired = case["target"]
    if f == "Checkout":
        needs = {k: k for k in CARD}
        records = {desired, case["decoy"]}
        valid = set(CARD)
        app_needed = "OpenBanking"
    elif f == "Order":
        needs = {"Reply to user": "Paid total | " + desired}
        records = {"Orders"}
        valid = set(needs.values()) | {"Paid total | " + case["decoy"]}
        app_needed = "OpenShop"
    else:
        needs = {"New Todo": desired}
        valid = {x["time"] for x in case["messages"]}
        records = {case["contact"]}
        app_needed = "OpenMessages"
    app = record = None
    revealed = False
    reads = {}
    evidence = []
    malformed = False
    for i, s in enumerate(steps):
        act, role, label = s.get("action"), s.get("target"), s.get("label")
        if not isinstance(label, str):
            label = None
        if not isinstance(act, str) or not isinstance(role, str):
            malformed = True
            continue
        if act == "click":
            if role == "app":
                app, record, revealed = label, None, False
            elif role in ("account", "conversation", "shop_view"):
                record = (
                    label
                    if role
                    == {
                        "Checkout": "account",
                        "Order": "shop_view",
                        "Message": "conversation",
                    }[f]
                    else None
                )
                revealed = False
            elif role == "reveal_card":
                revealed = label == "Show card details"
            elif role == "checkout":
                record = None
        if act == "read":
            key = s.get("save_as")
            if not isinstance(key, str) or not key:
                continue
            good = (
                app == app_needed
                and record in records
                and role == "table_row"
                and label in valid
            )
            if f == "Checkout":
                good = good and revealed
            reads.setdefault(key, []).append((i, good, record, label))
        if act != "input":
            continue
        if role != "field" or label not in needs:
            if f != "Checkout" or label not in ("Shipping Address", "Full Name"):
                malformed = True
            continue
        text = s.get("text")
        key = text.get("from") if isinstance(text, dict) else None
        options = reads.get(key, []) if isinstance(key, str) else []
        src = None
        observed = None
        context = None
        if len(options) != 1:
            status = "unresolved"
        else:
            src, good, context, observed = options[0]
            if not good:
                status = "unverified_read"
            elif observed != needs[label] or (f == "Checkout" and context != desired):
                status = "wrong"
            elif text.get("prefix"):
                status = "transformed"
            else:
                status = "aligned"
        evidence.append(
            dict(
                sink=i,
                destination=label,
                read=src,
                record=context,
                observed=observed,
                expected=needs[label],
                status=status,
            )
        )
    if any(e["status"] == "wrong" for e in evidence):
        return "wrong", "wrong_binding", evidence
    if Counter(e["destination"] for e in evidence) != Counter(needs.keys()):
        return "unknown", "missing_or_repeated_sink", evidence
    if malformed:
        return "unknown", "ambiguous_step", evidence
    for e in evidence:
        if e["status"] != "aligned":
            return "unknown", e["status"], evidence
    return "aligned", "traceable", evidence
