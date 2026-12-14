import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))

import json
import unittest

from tgvp.kbs_openapps_intent import SourceBinding, TransferIntent, public_intent
from tgvp.kbs_openapps_validation import validate
from tgvp.miniwob_env import Control, PageView
from tgvp.plan_dsl import WORKFLOW_DSL_VERSION, ActionSpec


class SourceValidationTest(unittest.TestCase):
    def setUp(self):
        page = {"page": "page_view"}
        label = {"label": "text"}
        self.specs = {
            ("click", "app"): ActionSpec(label, page),
            ("click", "record"): ActionSpec(page | label, page),
            ("read", "table_row"): ActionSpec(page | label, {"value": "text"}),
            ("input", "field"): ActionSpec(page | label | {"text": "text"}, page),
        }
        self.view = PageView(0, "A new application and an unseen task",
                             (Control(1, "app", "Archive"), Control(2, "app", "Forms")))
        self.intent = TransferIntent((SourceBinding("Amount", "Gross", (("record", "September"),)),))

        def step(name, action, role, **inputs):
            return {"id": name, "action": action, "role": role, "inputs": inputs,
                    "outputs": {key: {"type": value} for key, value in self.specs[action, role].outputs.items()}}

        steps = [
            step("archive", "click", "app", label="Archive"),
            step("record", "click", "record", page={"ref": ["archive", "page"]}, label="September"),
            step("gross", "read", "table_row", page={"ref": ["record", "page"]}, label="Gross"),
            step("net", "read", "table_row", page={"ref": ["record", "page"]}, label="Net"),
            step("form", "click", "app", label="Forms"),
            step("fill", "input", "field", page={"ref": ["form", "page"]}, label="Amount",
                 text={"ref": ["gross", "value"]}),
        ]
        self.body = {"version": WORKFLOW_DSL_VERSION, "slots": {}, "steps": steps}

    def verdict(self):
        return validate(json.dumps(self.body), self.view, self.specs, source_intent=self.intent)[2]

    def test_unseen_intent_exact_reference_pair(self):
        self.assertEqual(self.verdict().decision, "accept")
        self.body["steps"][5]["inputs"]["text"]["ref"][0] = "net"
        self.assertEqual([(issue.code, issue.path, issue.evidence["source_label"])
                          for issue in self.verdict().issues],
                         [("wrong_source", "/steps/5/inputs/text/ref/0", "Net")])

    def test_correct_field_in_wrong_record(self):
        self.body["steps"][1]["inputs"]["label"] = "August"
        self.assertEqual([issue.code for issue in self.verdict().issues], ["wrong_source"])

    def test_literal_is_not_a_runtime_read(self):
        self.body["steps"][5]["inputs"]["text"] = "500"
        self.assertEqual([(issue.code, issue.path) for issue in self.verdict().issues],
                         [("wrong_source", "/steps/5/inputs/text")])

    def test_empty_concatenation_preserves_unchanged_value(self):
        expr = {"op": "concat", "args": ["", {"ref": ["gross", "value"]}]}
        self.body["steps"][5]["inputs"]["text"] = expr
        self.assertEqual(self.verdict().decision, "accept")
        expr["args"][1]["ref"][0] = "net"
        self.assertEqual(self.verdict().issues[0].path, "/steps/5/inputs/text/args/1/ref/0")
        expr["args"] = ["added ", {"ref": ["gross", "value"]}]
        self.assertEqual(self.verdict().issues[0].code, "wrong_source")

    def test_deleted_sink_is_reported(self):
        self.body["steps"].pop()
        self.assertEqual([(i.code, i.evidence) for i in self.verdict().issues],
                         [("task_mismatch", {"missing_fields": ["Amount"]})])

    def test_source_tag_uses_bound_label(self):
        self.body["slots"]["field"] = {"role": "source", "type": "text", "value": "Gross"}
        self.body["steps"][2]["inputs"]["label"] = {"slot": "field"}
        self.assertEqual(self.verdict().decision, "accept")
        self.body["slots"]["field"]["value"] = "Net"
        self.assertEqual(self.verdict().issues[0].code, "wrong_source")

    def test_common_validator_rejects_invalid_references(self):
        self.body["steps"][5]["inputs"]["text"]["ref"][1] = "invalid"
        self.assertFalse(self.verdict().decision.startswith("accept"))
        self.assertNotIn("wrong_source", [issue.code for issue in self.verdict().issues])

    def test_e1_declarations_only_use_public_labels(self):
        goal = ("In OpenMessages, find the message from 'A. West' sent at 'Sep 17, 9:32 AM'. "
                "Add its exact body as a new todo in OpenTodos.")
        self.assertEqual(public_intent(goal).bindings,
                         (SourceBinding("New Todo", "Sep 17, 9:32 AM", (("conversation", "A. West"),)),))
