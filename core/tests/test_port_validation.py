import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))


import json
import unittest
from dataclasses import replace
from unittest.mock import patch

from test_plan_validation import CHECKBOXES, candidate

from tgvp.instantiation_comparison import REVISION_PROMPT
from tgvp.miniwob_env import (
    LARGE_CHECKBOX_TASK,
    NATIVE_ACTION_PORTS,
    TABLE_TASK,
    Control,
    PageView,
)
from tgvp.miniwob_execute import _typed
from tgvp.plan_dsl import ACTION_SPECS, WORKFLOW_DSL_VERSION
from tgvp.plan_structure import encode_structure_candidate
from tgvp.port_validation import (
    PORT_VALIDATOR_VERSION,
    build_port_revision_messages,
    validate_port_plan,
)
from tgvp.provider import Message

TABLE = PageView(0, "Enter the value that corresponds with each label into the form and submit when done.", (
    Control(1, "table_row", "Name", "Ada"), Control(2, "table_row", "City", "Paris"),
    Control(3, "table_answer_field", "Name", ""), Control(4, "table_answer_field", "City", ""),
    Control(5, "submit_button", "Submit"),
))


def table_plan():
    return {"version": WORKFLOW_DSL_VERSION, "slots": {}, "steps": [
        {"id": "read-name", "action": "read", "role": "table_row", "inputs": {"label": "Name"},
         "outputs": {"value": {"type": "text"}}},
        {"id": "fill-name", "action": "input", "role": "table_answer_field",
         "inputs": {"label": "Name", "text": {"ref": ["read-name", "value"]}}},
        {"id": "read-city", "action": "read", "role": "table_row", "inputs": {"label": "City"},
         "outputs": {"value": {"type": "text"}}},
        {"id": "fill-city", "action": "input", "role": "table_answer_field",
         "inputs": {"label": "City", "text": {"ref": ["read-city", "value"]}}},
        {"id": "submit", "action": "click", "role": "submit_button", "after": ["fill-name", "fill-city"]},
    ]}


class PortValidationTest(unittest.TestCase):
    def validate(self, original, page=TABLE, *, task=TABLE_TASK):
        raw = original if isinstance(original, str) else json.dumps(original)
        graph = encode_structure_candidate(raw, dsl_version=WORKFLOW_DSL_VERSION, action_specs=NATIVE_ACTION_PORTS[task])
        return validate_port_plan(graph, task=task, first_screen=page, version=PORT_VALIDATOR_VERSION)

    def assert_issue(self, result, code, path, step, decision="revise"):
        self.assertEqual(result.decision, decision, result.issues)
        matches = [i for i in result.issues if (i.code, i.path, i.step_id) == (code, path, step)]
        self.assertEqual(len(matches), 1, result.issues)
        return matches[0].evidence

    def test_public_literal_and_independent_order_are_valid(self):
        plan = table_plan()
        self.assertEqual(self.validate(plan).decision, "accept")
        plan["steps"][:4] = plan["steps"][2:4] + plan["steps"][:2]
        self.assertEqual(self.validate(plan).decision, "accept")
        fills = [step for step in plan["steps"] if step["action"] == "input"]
        fills[0]["inputs"]["text"] = "Paris"
        fills[1]["inputs"]["text"] = {"slot": "name"}
        plan["slots"]["name"] = {"role": "table_value", "type": "text", "value": "Ada"}
        plan["steps"] = [*fills, plan["steps"][-1]]
        self.assertEqual(self.validate(plan).decision, "accept")
        fills[0]["inputs"]["text"] = "Prague"
        self.assert_issue(self.validate(plan), "task_mismatch", "/steps/0/inputs/text", "fill-city")

    def test_same_type_and_value_cannot_hide_an_explicit_wrong_source(self):
        plan = table_plan()
        plan["steps"][1]["inputs"]["text"]["ref"][0] = "read-city"
        page = replace(TABLE, controls=(TABLE.controls[0], replace(TABLE.controls[1], value="Ada"), *TABLE.controls[2:]))
        result = self.validate(plan, page)
        evidence = self.assert_issue(result, "wrong_source", "/steps/1/inputs/text/ref/0", "fill-name")
        self.assertEqual(evidence["producer_port"], "/steps/2/outputs/value")
        self.assertEqual(evidence["source_label_path"], "/steps/2/inputs/label")
        self.assertEqual(evidence["consumer_reference"], "/steps/1/inputs/text/ref")

    def test_wrong_undeclared_and_unknown_output_paths(self):
        plan = table_plan()
        plan["steps"][0]["outputs"]["other"] = {"type": "text"}
        plan["steps"][1]["inputs"]["text"]["ref"][1] = "other"
        result = self.validate(plan)
        self.assert_issue(result, "invalid_reference", "/steps/1/inputs/text/ref/1", "fill-name")
        self.assert_issue(result, "invalid_output", "/steps/0/outputs/other/type", "read-name")
        plan = table_plan()
        plan["steps"][0]["outputs"].clear()
        self.assert_issue(self.validate(plan), "invalid_reference", "/steps/1/inputs/text/ref/1", "fill-name")
        plan = table_plan()
        plan["steps"][1]["inputs"]["text"]["ref"].append("bogus")
        self.assert_issue(self.validate(plan), "invalid_reference", "/steps/1/inputs/text/ref/2", "fill-name")

    def test_extra_transfer_uses_consumer_position_and_reports_source(self):
        plan = table_plan()
        plan["steps"][4]["inputs"] = {"payload": {"ref": ["read-name", "value"]}}
        evidence = self.assert_issue(self.validate(plan), "extra_transfer", "/steps/4/inputs/payload", "submit")
        self.assertEqual(evidence["transfers"][0]["producer_port"], "/steps/0/outputs/value")

    def test_type_disagreement_is_reported_at_declaration_and_transfer(self):
        plan = table_plan()
        plan["steps"][0]["outputs"]["value"]["type"] = "bool"
        result = self.validate(plan)
        self.assert_issue(result, "invalid_output", "/steps/0/outputs/value/type", "read-name")
        evidence = self.assert_issue(result, "incompatible_binding", "/steps/1/inputs/text/ref", "fill-name")
        self.assertEqual((evidence["actual"], evidence["expected"], evidence["check"]), ("bool", "text", "port_type"))

    def test_numeric_runtime_value_and_declared_port_type_are_checked_separately(self):
        task = "search-engine"
        specs = {key: ACTION_SPECS[key] for key in (("click", "search_button"), ("click", "result_link"))}
        plan = {"version": WORKFLOW_DSL_VERSION, "slots": {}, "steps": [
            {"id": "search", "action": "click", "role": "search_button", "outputs": {
                "page": {"type": "page_view"}, "passed": {"type": "nonnegative_int", "value": 1},
            }},
            {"id": "open", "action": "click", "role": "result_link",
             "inputs": {"page": {"ref": ["search", "page"]}, "index": {"ref": ["search", "passed"]}}},
        ]}
        page = PageView(0, "", (Control(1, "search_button", "Search"),))
        self.assertEqual(_typed(1, "nonnegative_int", "passed"), _typed(1, "positive_int", "index"))
        with patch.dict(NATIVE_ACTION_PORTS, {task: specs}):
            result = self.validate(plan, page, task=task)
            evidence = self.assert_issue(result, "incompatible_binding", "/steps/1/inputs/index/ref", "open")
            self.assertEqual((evidence["actual"], evidence["expected"]), ("nonnegative_int", "positive_int"))
            plan["steps"][1]["inputs"]["index"] = {"op": "add", "args": [{"ref": ["search", "passed"]}, 0]}
            self.assertEqual(self.validate(plan, page, task=task).decision, "accept")
            plan["steps"][1]["inputs"]["index"] = 1
            self.assertEqual(self.validate(plan, page, task=task).decision, "accept")

    def test_required_input_and_referenced_slot_keep_different_locations(self):
        plan = table_plan()
        fill = plan["steps"][1]["inputs"]
        del fill["text"]
        self.assert_issue(self.validate(plan), "missing_input", "/steps/1/inputs/text", "fill-name")
        fill["text"] = {"slot": "value"}
        self.assert_issue(self.validate(plan), "missing_slot", "/steps/1/inputs/text/slot", "fill-name")
        plan["slots"]["value"] = {"role": "table_value", "type": "text"}
        self.assert_issue(self.validate(plan), "missing_slot", "/slots/value/value", "fill-name")
        plan["slots"]["value"]["value"] = "Ada"
        self.assertEqual(self.validate(plan).decision, "accept")

    def test_each_branch_resolves_its_own_source(self):
        plan = table_plan()
        alternate = plan["steps"][0] | {"id": "read-name-again"}
        plan["steps"].insert(1, alternate)
        fill = plan["steps"][2]
        fill["inputs"]["text"]["ref"][0] = "$from"
        fill["cases"] = [{"from": "read-name", "when": True}, {"from": "read-name-again", "when": True}]
        self.assertEqual(self.validate(plan).decision, "accept")
        fill["cases"][1]["from"] = "read-city"
        evidence = self.assert_issue(self.validate(plan), "wrong_source", "/steps/2/inputs/text/ref/0", "fill-name")
        self.assertEqual((evidence["case"], evidence["source_step"]), (1, "read-city"))
        self.assertEqual(evidence["branch_source"], "/steps/2/cases/1/from")

    def test_inactive_optional_branch_and_unavailable_required_action(self):
        plan = table_plan()
        optional = plan["steps"][0] | {"id": "alternate", "cases": [{"from": "read-name", "when": False}]}
        plan["steps"].insert(1, optional)
        fill = plan["steps"][2]
        fill["inputs"]["text"]["ref"][0] = "$from"
        fill["cases"] = [{"from": "read-name", "when": True}, {"from": "alternate", "when": True}]
        self.assertEqual(self.validate(plan).decision, "accept")
        fill["cases"].pop(0)
        self.assert_issue(self.validate(plan), "invalid_order", "/steps/5/after/0", "submit")

    def test_known_submission_prerequisite_and_cycle_use_original_locations(self):
        plan = table_plan()
        plan["steps"][-1]["after"].remove("fill-name")
        evidence = self.assert_issue(self.validate(plan), "invalid_order", "/steps/4/after", "submit")
        self.assertEqual(evidence["required_target"], "Name")
        plan = table_plan()
        plan["steps"][0]["after"] = ["fill-name"]
        self.assert_issue(self.validate(plan), "invalid_order", "/steps/0/after/0", "read-name")

    def test_visible_target_ambiguity_and_checkbox_goal(self):
        page = replace(TABLE, controls=(*TABLE.controls, replace(TABLE.controls[2], ref=6)))
        self.assert_issue(self.validate(table_plan(), page), "ambiguous_target", "/steps/1/inputs/label", "fill-name")
        plan = candidate("checkboxes") | {"version": WORKFLOW_DSL_VERSION}
        self.assertEqual(self.validate(plan, CHECKBOXES, task=LARGE_CHECKBOX_TASK).decision, "accept")
        plan["slots"]["a_label"]["value"] = "D"
        result = self.validate(plan, CHECKBOXES, task=LARGE_CHECKBOX_TASK)
        self.assert_issue(result, "task_mismatch", "/steps/0/inputs/label", "a")
        self.assert_issue(result, "task_mismatch", "/steps", None)

    def test_parse_and_graph_errors_have_distinct_decisions(self):
        self.assert_issue(self.validate("{\n"), "invalid_json", "", None, decision="reject")
        plan = table_plan()
        plan["steps"][1]["inputs"]["text"]["ref"][0] = "absent"
        self.assert_issue(self.validate(plan), "unknown_source", "/steps/1/inputs/text/ref/0", None)

    def test_revision_messages_only_project_public_diagnostics(self):
        plan = table_plan()
        plan["steps"][1]["inputs"]["text"] = "unexpected value"
        result = self.validate(plan)
        self.assertEqual(result.issues[0].evidence["expected"], "Ada")
        public = (Message("user", TABLE.instruction),)
        raw = json.dumps(plan)
        messages = build_port_revision_messages(public, raw, result)
        self.assertEqual(messages[:-2], public)
        self.assertEqual(messages[-2], Message("assistant", raw))
        self.assertEqual(json.loads(messages[-1].content.removeprefix(REVISION_PROMPT)), {
            "decision": "revise", "issues": [
                {"code": "task_mismatch", "severity": "error", "path": "/steps/1/inputs/text", "step_id": "fill-name"},
            ],
        })


if __name__ == "__main__":
    unittest.main()
