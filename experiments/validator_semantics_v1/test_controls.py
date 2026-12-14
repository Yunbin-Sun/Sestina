"""Hand-defined semantic checks, invented after the arm digest. No archived plans."""

import unittest
import json
from copy import deepcopy


def controls():
    goal = "In OpenMessages, find the message from 'Test A' sent at '08:11'. Add its exact body as a new todo in OpenTodos."
    pg = dict(
        instruction=goal,
        controls=[
            dict(ref=i, role="app", label=k, value=None)
            for i, k in enumerate(["OpenMessages", "OpenTodos"], 1)
        ],
    )

    # Constructed records: both Test A and Test B contain 08:11 and 08:12.
    def step(i, action, role, label, parent=None, **fields):
        inputs = dict(label=label, **fields)
        if parent:
            inputs["page"] = {"ref": [parent, "page"]}
        outputs = (
            {"value": {"type": "text"}}
            if action == "read"
            else {"page": {"type": "page_view"}}
        )
        return dict(id=i, action=action, role=role, inputs=inputs, outputs=outputs)

    base = dict(
        version="tgvp-plan-v2",
        slots={},
        steps=[
            step("open", "click", "app", "OpenMessages"),
            step("select", "click", "conversation", "Test A", "open"),
            step("read", "read", "table_row", "08:11", "select"),
            step("todo", "click", "app", "OpenTodos") | dict(after=["read"]),
            step(
                "write",
                "input",
                "field",
                "New Todo",
                "todo",
                text={"ref": ["read", "value"]},
            ),
            step("submit", "click", "submit", "Add", "write"),
        ],
    )
    for tag, truth, codes in [
        ("direct", "aligned", []),
        ("empty", "aligned", []),
        ("nested_empty", "aligned", []),
        ("suffix", "aligned", ["value_transformation"]),
        ("space", "aligned", ["value_transformation"]),
        ("wrong_record", "wrong", ["wrong_source"]),
        ("wrong_row", "wrong", ["wrong_source"]),
        ("both_faults", "wrong", ["wrong_source", "value_transformation"]),
        ("literal", "unknown", ["untraceable_source"]),
        ("no_record", "unknown", ["untraceable_source"]),
        ("missing_sink", "unknown", []),
        ("dangling", "unknown", []),
    ]:
        q = deepcopy(base)
        s = q["steps"]
        w = s[4]["inputs"]
        ref = w["text"]

        def concat(a, b):
            return {"op": "concat", "args": [a, b]}

        if tag == "empty":
            w["text"] = concat("", ref)
        if tag == "nested_empty":
            w["text"] = concat(concat("", ref), "")
        if tag == "suffix":
            w["text"] = concat(ref, "!")
        if tag in ("space", "both_faults"):
            w["text"] = concat(" ", ref)
        if tag == "wrong_record":
            s[1]["inputs"]["label"] = "Test B"
        if tag in ("wrong_row", "both_faults"):
            s[2]["inputs"]["label"] = "08:12"
        if tag == "literal":
            w["text"] = "same text"
        if tag == "no_record":
            s[2]["inputs"]["page"]["ref"][0] = "open"
        if tag == "missing_sink":
            w["label"] = "Other field"
        if tag == "dangling":
            ref["ref"][0] = "absent"
        yield tag, truth, codes, pg, q, "extension"
    # Two rows deliberately have identical values. Consumer labels determine identity.
    table = dict(
        instruction="Enter the value that corresponds with each label into the form and submit when done.",
        controls=[
            dict(ref=i, role=r, label=k, value=v)
            for i, (r, k, v) in enumerate(
                [
                    ("table_row", "A", "same"),
                    ("table_row", "B", "same"),
                    ("table_answer_field", "A", ""),
                    ("submit_button", "Submit", None),
                ],
                1,
            )
        ],
    )
    for tag, truth, codes in [
        ("same_value_wrong_row", "wrong", ["wrong_source"]),
        ("equal_literal", "unknown", ["untraceable_source"]),
        ("bad_literal", "unknown", ["untraceable_source"]),
        ("bad_order", "aligned", []),
    ]:
        read = step(
            "lookup", "read", "table_row", "B" if tag == "same_value_wrong_row" else "A"
        )
        expr = {"equal_literal": "same", "bad_literal": "other"}.get(
            tag, {"ref": ["lookup", "value"]}
        )
        write = dict(
            id="field",
            action="input",
            role="table_answer_field",
            inputs=dict(label="A", text=expr),
            outputs={},
        )
        submit = dict(
            id="finish", action="click", role="submit_button", inputs={}, outputs={}
        )
        if tag != "bad_order":
            submit["after"] = ["field"]
        yield (
            tag,
            truth,
            codes,
            table,
            dict(version="tgvp-plan-v2", slots={}, steps=[read, write, submit]),
            "mini",
        )


def check():
    from arms import run

    rows = []
    for name, truth, codes, pg, q, route in controls():
        a = run(json.dumps(q), json.dumps(pg), route)
        assert set(a["codes2"]) == set(codes), name
        assert set(a["codes1"]) == ({"wrong_source"} if truth == "wrong" else set()), (
            name
        )
        if name in ["missing_sink", "bad_literal", "bad_order"]:
            assert all(a[f"v{i}"] == "revise" for i in range(3)), name
            assert ("invalid_order" if name == "bad_order" else "task_mismatch") in [
                x[0] for x in a["common"]
            ]
        if name == "dangling":
            assert a["stage"] == "early_block"
        elif name == "missing_sink":
            assert a["stage"] == "no_target"
        else:
            assert a["stage"] == "target"
        if name in ["equal_literal", "direct", "nested_empty", "empty"]:
            assert a["v2"] == "accept"
        if codes and route == "extension":
            assert a["v2"] == "revise"
        rows.append(
            dict(
                name=name,
                truth=truth,
                expected=codes,
                **{
                    k: a[k]
                    for k in (
                        "stage",
                        "common",
                        "codes0",
                        "codes1",
                        "codes2",
                        "v0",
                        "v1",
                        "v2",
                    )
                },
            )
        )
    return rows


class Checks(unittest.TestCase):
    def test_static_contracts(self):
        self.assertEqual(len(check()), 16)

    def test_no_denominator(self):
        from study import rate

        self.assertEqual(rate(0, 0), "NA")

    def test_unchecked_is_not_negative(self):
        from study import summary

        row = dict(
            stage="no_intent",
            truth="aligned",
            task="demo",
            raw_sha="x",
            fingerprint="x",
            origin="",
            v0="revise",
            codes0={},
            wrong=[],
            sinks=[],
        )
        z = summary("test", [row], 0)
        self.assertEqual(
            (z["fpr_checked"], z["aligned_unchecked"], z["entered"]), ("NA", 1, 0)
        )


if __name__ == "__main__":
    unittest.main()
