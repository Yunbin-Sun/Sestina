import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))

"""验证候选交付判定、反馈位置和静态检查边界。"""

import json
import unittest
from dataclasses import asdict, replace
from pathlib import Path

from tgvp.miniwob_env import Control, PageView
from tgvp.plan import DSL_VERSION, encode_candidate
from tgvp.plan_validation import validate_plan
from tgvp.template_planning import understand_task


FIXTURES = Path(__file__).parent / "fixtures/plans"
SEARCH = PageView(0, 'Use the textbox to enter "Ada" and press "Search", then find and click the 8th search result.', (
    Control(1, "search_box", "", ""), Control(2, "search_button", "Search"),
))
CHECKBOXES = PageView(0, "Select A, B, C and click Submit.", (
    Control(1, "target_checkbox", "A", False), Control(2, "target_checkbox", "B", False),
    Control(3, "target_checkbox", "C", False), Control(4, "target_checkbox", "D", False),
    Control(5, "submit_button", "Submit"),
))


def candidate(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


class PlanValidationTest(unittest.TestCase):
    def validate(self, plan, page=SEARCH):
        raw = plan if isinstance(plan, str) else json.dumps(plan)
        encoded = encode_candidate(raw, dsl_version=DSL_VERSION)
        return validate_plan(encoded, understand_task(page))

    def assert_issue(self, verdict, code, path, step_id, *, decision="revise"):
        self.assertEqual(verdict.decision, decision)
        found = [issue for issue in verdict.issues if (issue.code, issue.path, issue.step_id) == (code, path, step_id)]
        self.assertEqual(len(found), 1, verdict.issues)
        self.assertTrue(found[0].evidence)
        return found[0]

    def test_parser_rejection_retains_error_location(self):
        issue = self.assert_issue(self.validate("{\n} trailing"), "invalid_json", "", None, decision="reject")
        self.assertEqual(issue.evidence["line"], 2)
        self.assertEqual(issue.severity, "error")

    def test_parsed_candidate_with_encoding_issue_can_be_revised(self):
        plan = candidate("search-direct")
        plan["steps"][1]["after"] = ["unknown"]
        issue = self.assert_issue(self.validate(plan), "unknown_source", "/steps/1/after/0", "b")
        self.assertEqual(issue.evidence["stage"], "encode")

    def test_valid_routes_and_reordered_steps_leave_candidate_untouched(self):
        for name, page in (("search-direct", SEARCH), ("search-next", SEARCH), ("checkboxes", CHECKBOXES)):
            with self.subTest(name=name):
                plan = candidate(name)
                plan["steps"].reverse()
                encoded = encode_candidate(json.dumps(plan), dsl_version=DSL_VERSION)
                before = asdict(encoded)
                verdict = validate_plan(encoded, understand_task(page))
                self.assertEqual((verdict.decision, verdict.issues), ("accept", ()))
                self.assertEqual(asdict(encoded), before)

    def test_missing_slot_points_to_value_and_consumer(self):
        plan = candidate("search-direct")
        for missing in (False, True):
            with self.subTest(undeclared=missing):
                if missing:
                    del plan["slots"]["query"]
                else:
                    del plan["slots"]["query"]["value"]
                path = "/steps/0/inputs/text/slot" if missing else "/slots/query/value"
                self.assert_issue(self.validate(plan), "missing_slot", path, "a")

    def test_after_and_output_dependencies_can_form_cycles(self):
        plan = candidate("search-direct")
        plan["steps"][0]["after"] = ["b"]
        self.assert_issue(self.validate(plan), "invalid_order", "/steps/0/after/0", "a")

        plan = candidate("search-direct")
        plan["steps"][3]["after"] = ["e"]
        self.assert_issue(self.validate(plan), "invalid_order", "/steps/4/inputs/page/ref/0", "e")

    def test_repeat_self_loop_requires_an_independent_entry(self):
        plan = candidate("search-next")
        repeat = plan["steps"][2]["cases"][1]
        plan["steps"][2]["cases"] = [repeat]
        self.assert_issue(self.validate(plan), "invalid_order", "/steps/2/cases/0/from", "f")
        repeat["repeat"] = False
        self.assert_issue(self.validate(plan), "invalid_order", "/steps/2/cases/0/from", "f")

    def test_first_page_only_depends_on_requested_rank(self):
        plan = candidate("search-direct")
        plan["steps"] = plan["steps"][:3]
        self.assert_issue(self.validate(plan), "missing_pagination", "/steps/2/inputs/page", "c")
        first = replace(SEARCH, instruction=SEARCH.instruction.replace("8th", "1st"))
        plan["slots"]["rank"]["value"] = 1
        self.assertEqual(self.validate(plan, first).decision, "accept")

    def test_click_uses_navigation_output_but_index_can_read_first_page(self):
        plan = candidate("search-direct")
        self.assertEqual(self.validate(plan).decision, "accept")
        target = plan["steps"][-1]
        target["cases"] = [{"from": "d", "when": True}]
        target["inputs"]["page"] = {"ref": ["b", "page"]}
        self.assert_issue(self.validate(plan), "stale_result_page", "/steps/4/inputs/page", "e")
        target["inputs"]["page"] = {"ref": ["$from", "page"]}
        self.assertEqual(self.validate(plan).decision, "accept")

    def test_constant_false_entry_cannot_start_a_loop(self):
        plan = candidate("search-next")
        plan["steps"][2]["cases"][0]["when"] = False
        self.assert_issue(self.validate(plan), "invalid_order", "/steps/2/cases/1/from", "f")

    def test_each_branch_source_must_supply_the_referenced_output(self):
        plan = candidate("search-next")
        plan["steps"][-1]["cases"].append({"from": "a", "when": True})
        issue = self.assert_issue(self.validate(plan), "invalid_reference", "/steps/3/inputs/page/ref", "g")
        self.assertEqual(issue.evidence["source_step"], "a")

    def test_slot_literals_and_operator_types(self):
        for expr in (
            True, 0, {"ref": ["b", "page", "results"]},
            {"op": "sub", "args": [1, 2]}, {"op": "lt", "args": [1, 2]},
        ):
            with self.subTest(expr=expr):
                plan = candidate("search-direct")
                plan["steps"][-1]["inputs"]["index"] = expr
                self.assert_issue(self.validate(plan), "incompatible_binding", "/steps/4/inputs/index", "e")
        plan = candidate("search-direct")
        plan["slots"]["rank"]["value"] = True
        self.assert_issue(self.validate(plan), "incompatible_binding", "/slots/rank/value", "c")

    def test_operation_with_known_zero_divisor_is_revisable(self):
        plan = candidate("search-direct")
        plan["steps"][-1]["inputs"]["index"] = {"op": "mod", "args": [{"slot": "rank"}, 0]}
        self.assert_issue(self.validate(plan), "incompatible_binding", "/steps/4/inputs/index/args/1", "e")

    def test_output_declaration_and_page_fields_follow_action_specs(self):
        plan = candidate("search-direct")
        plan["steps"][1]["outputs"]["page"]["type"] = "text"
        self.assert_issue(self.validate(plan), "invalid_output", "/steps/1/outputs/page/type", "b")

        plan = candidate("search-direct")
        plan["steps"][-1]["inputs"]["page"] = {"ref": ["d", "page", "hidden_field"]}
        self.assert_issue(self.validate(plan), "invalid_reference", "/steps/4/inputs/page/ref", "e")

    def test_visible_targets_require_exactly_one_match(self):
        plan = candidate("checkboxes")
        doubled = replace(CHECKBOXES, controls=(*CHECKBOXES.controls, Control(6, "target_checkbox", "A", False)))
        issue = self.assert_issue(self.validate(plan, doubled), "ambiguous_target", "/steps/0/inputs/label", "a")
        self.assertEqual(issue.evidence["selector"], {"label": "A"})
        missing = replace(CHECKBOXES, controls=CHECKBOXES.controls[1:])
        self.assert_issue(self.validate(plan, missing), "missing_target", "/steps/0/inputs/label", "a")

    def test_search_rank_aliases_keep_the_first_graph_for_correct_and_wrong_values(self):
        plan = candidate("search-direct")
        # 槽名与所有受支持的角色拼写不同，名次语义只取自声明。
        plan = json.loads(json.dumps(plan).replace('"rank"', '"position"'))
        original = encode_candidate(json.dumps(plan), dsl_version=DSL_VERSION)
        self.assertIsNotNone(original.structure_class)
        for role in ("result_rank", "global_rank", "rank"):
            for rank in (8, 7):
                with self.subTest(role=role, rank=rank):
                    plan["slots"]["position"].update(role=role, value=rank)
                    encoded = encode_candidate(json.dumps(plan), dsl_version=DSL_VERSION)
                    self.assertEqual(encoded.structure_class, original.structure_class)
                    self.assertEqual(encoded.candidate.slots["position"].role, role)
                    verdict = validate_plan(encoded, understand_task(SEARCH))
                    if rank == 8:
                        self.assertEqual((verdict.decision, verdict.issues), ("accept", ()))
                    else:
                        issue = self.assert_issue(verdict, "task_mismatch", "/slots/position/value", "c")
                        self.assertEqual((issue.evidence["expected"], issue.evidence["actual"]), (8, 7))

    def test_inline_rank_requires_a_binding_even_if_a_correct_slot_is_declared(self):
        raw = (FIXTURES / "search-direct.json").read_text()
        for number in (7, 8):
            for declared in (True, False):
                with self.subTest(number=number, declared=declared):
                    plan = json.loads(raw, object_hook=lambda obj: number if obj == {"slot": "rank"} else obj)
                    if not declared:
                        del plan["slots"]["rank"]
                    encoded = encode_candidate(json.dumps(plan), dsl_version=DSL_VERSION)
                    self.assertIsNotNone(encoded.structure_class)
                    verdict = validate_plan(encoded, understand_task(SEARCH))
                    self.assert_issue(verdict, "unbound_result_rank", "/steps/2/inputs/index", "c")
                    self.assert_issue(verdict, "unbound_result_rank", "/steps/4/inputs/index", "e")

    def test_rank_binding_survives_scalar_outputs_and_formula_constants(self):
        plan = candidate("search-direct")
        # 7 是公式偏移，任务名次经搜索步骤的标量输出传给后续索引。
        plan["steps"][1]["outputs"]["passed"] = {
            "type": "nonnegative_int", "value": {"op": "add", "args": [{"slot": "rank"}, 7]},
        }
        plan["steps"][2]["cases"][0]["when"] = True
        plan["steps"][2]["inputs"]["index"] = {"op": "sub", "args": [{"ref": ["$from", "passed"]}, 7]}
        self.assertEqual(self.validate(plan).decision, "accept")
        plan["steps"][1]["outputs"]["passed"]["value"]["args"][0] = 7
        self.assert_issue(self.validate(plan), "unbound_result_rank", "/steps/2/inputs/index", "c")

    def test_a_literal_index_is_global_on_the_initial_page_and_local_after_paging(self):
        plan = candidate("search-direct")
        plan["steps"][4]["inputs"]["index"] = 2
        self.assertEqual(self.validate(plan).decision, "accept")
        plan["steps"][2]["inputs"]["index"] = 7
        issue = self.assert_issue(self.validate(plan), "task_mismatch", "/steps/2/inputs/index", "c")
        self.assertEqual((issue.evidence["expected"], issue.evidence["actual"]), (8, 7))

    def test_task_values_and_required_action_order(self):
        plan = candidate("checkboxes")
        plan["slots"]["a_label"]["value"] = "D"
        plan["steps"][-1]["after"].remove("b")
        verdict = self.validate(plan, CHECKBOXES)
        self.assert_issue(verdict, "task_mismatch", "/steps/0/inputs/label", "a")
        self.assert_issue(verdict, "invalid_order", "/steps/3/after", "submit")

        plan = candidate("search-direct")
        plan["slots"]["rank"]["value"] = 7
        plan["steps"][0]["inputs"]["text"] = "Other text"
        del plan["steps"][1]["after"]
        verdict = self.validate(plan)
        self.assert_issue(verdict, "task_mismatch", "/slots/rank/value", "c")
        self.assert_issue(verdict, "task_mismatch", "/steps/0/inputs/text", "a")
        self.assert_issue(verdict, "invalid_order", "/steps/1/after", "b")

    def test_unrecognized_task_only_warns_when_plan_checks_pass(self):
        page = replace(SEARCH, instruction="Custom search")
        plan = candidate("search-direct")
        issue = self.assert_issue(self.validate(plan, page), "unrecognized_instruction", "", None,
                                  decision="accept_with_warning")
        self.assertEqual(issue.severity, "warning")
        plan["slots"]["query"]["value"] = None
        self.assert_issue(self.validate(plan, page), "missing_slot", "/slots/query/value", "a")


if __name__ == "__main__":
    unittest.main()
