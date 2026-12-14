import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))


import json
import unittest
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from tgvp.experiment_manifest import ROOT, write_json
from tgvp.miniwob_env import (
    LARGE_CHECKBOX_TASK,
    TABLE_TASK,
    Control,
    PageView,
    catalog_screen,
)
from tgvp.native_task_catalog import planner_input
from tgvp.plan import encode_candidate
from tgvp.plan_dsl import WORKFLOW_DSL_VERSION
from tgvp.plan_validation import validate_plan
from tgvp.template_planning import understand_task
from tgvp.template_retrieval import (
    FULL,
    GUIDED,
    REMOVE_SLOT_CONSTRAINTS,
    REMOVE_TEMPLATE,
    MiniLMSemantic,
    RetrievalSettings,
    accepted_candidate,
    build_generation_input,
    config_document,
    load_library,
    load_settings,
    prepare_template_route,
    rank_candidates,
    score_candidates,
)


class TemplateRetrievalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = load_library(ROOT / "templates/workflow-library-v2.json")
        cls.checkbox, cls.paragraph, cls.spinner = cls.library.templates
        cls.page = PageView(0, "Select Ada, Eda and click Submit.", (
            Control(1, "target_checkbox", "Ada"), Control(2, "target_checkbox", "Eda"),
            Control(3, "submit_button", "Submit"),
        ))
        cls.table = PageView(0, "Enter the value that corresponds with each label into the form and submit when done.", (
            Control(1, "table_row", "Name", "Ada"), Control(2, "table_answer_field", "Name", ""),
            Control(3, "submit_button", "Submit"),
        ))

    def test_exact_threshold_stable_id_and_original_query(self):
        earlier = replace(self.checkbox, template=replace(self.checkbox.template, id="a-first"))
        library = replace(self.library, templates=(self.checkbox, earlier))
        score = Mock(return_value=(Fraction(1, 2),) * 2)
        settings = RetrievalSettings(Fraction(0), Fraction(7, 10), "base")
        route = prepare_template_route(LARGE_CHECKBOX_TASK, self.page, library, settings, score)
        self.assertEqual(route.selected.template.id, "a-first")
        self.assertEqual([row.total for row in route.scores.candidates], [Fraction(7, 10)] * 2)
        score.assert_called_once_with(self.page.instruction, library.templates)
        raised = replace(settings, threshold=Fraction(71, 100))
        rejected = prepare_template_route(LARGE_CHECKBOX_TASK, self.page, library, raised, score)
        self.assertEqual(rejected.fallback.code, "below_threshold")
        self.assertIsNone(rejected.selected)

    def test_structure_can_switch_same_intent_choice_without_changing_slot_score(self):
        incomplete = replace(self.checkbox, template=replace(self.checkbox.template, id="limited", capabilities=()))
        library = replace(self.library, templates=(incomplete, self.checkbox))
        scores = score_candidates(understand_task(self.page), library, lambda *_: (Fraction(1), Fraction(4, 5)))
        self.assertEqual([row.slot for row in scores.candidates], [1, 1])
        self.assertEqual([row.structure for row in scores.candidates], [Fraction(1, 4), 1])
        self.assertEqual(accepted_candidate(rank_candidates(scores, Fraction(0)), Fraction(7, 10)).template_id,
                         "limited")
        self.assertEqual(accepted_candidate(rank_candidates(scores, Fraction(1, 5)), Fraction(7, 10)).template_id,
                         self.checkbox.template.id)
        unknown_structure = replace(understand_task(self.page), required_structure=())
        scores = score_candidates(unknown_structure, library, lambda *_: (Fraction(1), Fraction(4, 5)))
        self.assertTrue(all(row.structure is None and row.total == row.base
                            for row in rank_candidates(scores, Fraction(1, 2)).candidates))

    def test_slot_score_retains_zero_but_requires_nonempty_list(self):
        nothing = replace(self.page, instruction="Select nothing and click Submit.")
        settings = RetrievalSettings(Fraction(0), Fraction(1, 2), "test")
        perfect = lambda _, entries: (Fraction(1),) * len(entries)
        route = prepare_template_route(LARGE_CHECKBOX_TASK, nothing, self.library, settings, perfect)
        self.assertEqual(route.scores.candidates[0].slot, 0)
        raw = json.loads(route.program_raw)
        self.assertEqual(raw["slots"], {})
        self.assertEqual([(step["role"], step["after"]) for step in raw["steps"]], [("submit_button", [])])

        spinner = PageView(0, "Select 0 with the spinner and hit Submit.", (
            Control(1, "spinner", "", "1"), Control(2, "spinner_up", ""), Control(3, "spinner_down", ""),
            Control(4, "submit_button", "Submit"),
        ))
        route = prepare_template_route("use-spinner", spinner, self.library, settings, perfect)
        self.assertEqual(route.scores.candidates[0].slot, 1)
        self.assertEqual(json.loads(route.program_raw)["slots"]["target_value"]["value"], 0)

    def test_wrong_choice_and_instantiation_failure_stay_accepted_and_keep_guidance(self):
        settings = RetrievalSettings(Fraction(0), Fraction(1, 2), "test")
        perfect = lambda *_: (Fraction(1),)
        route = prepare_template_route(TABLE_TASK, self.table, self.library, settings, perfect)
        row = route.record("table")
        self.assertEqual(row["intent"], "read_and_submit")
        self.assertEqual(row["candidates"][0]["structure"], Fraction(1, 5))
        self.assertEqual(row["selected_template_id"], self.paragraph.template.id)
        self.assertEqual((row["A"], row["R"], row["first_draft_source"]), (True, True, "model_fallback"))
        self.assertEqual(route.fallback.path, "/context/slots/word_index")
        full = build_generation_input(TABLE_TASK, self.table, FULL, route)
        guided = build_generation_input(TABLE_TASK, self.table, GUIDED, route)
        optional = build_generation_input(TABLE_TASK, self.table, REMOVE_SLOT_CONSTRAINTS, route)
        self.assertEqual((full.source, guided.source, optional.source), ("model_fallback", "template_guided", "model_fallback"))
        self.assertEqual(full.skeleton_sha256, guided.skeleton_sha256)
        self.assertEqual(full.skeleton_sha256, optional.skeleton_sha256)
        self.assertEqual(full.messages[1], optional.messages[1])
        self.assertEqual(json.loads(guided.messages[-1].content)["template"], json.loads(self.paragraph.skeleton))

        missing = replace(self.page, controls=self.page.controls[1:])
        route = prepare_template_route(LARGE_CHECKBOX_TASK, missing, self.library, settings, perfect)
        self.assertTrue(route.record("missing")["A"] and route.record("missing")["R"])
        self.assertEqual(route.fallback.path, "/context/slots/targets/0")

    def test_shared_untouched_skeleton_and_two_generation_switches(self):
        settings = RetrievalSettings(Fraction(1, 10), Fraction(7, 10), "test")
        route = prepare_template_route(LARGE_CHECKBOX_TASK, self.page, self.library, settings, lambda *_: (Fraction(1),))
        program = build_generation_input(LARGE_CHECKBOX_TASK, self.page, FULL, route)
        guided = build_generation_input(LARGE_CHECKBOX_TASK, self.page, GUIDED, route)
        optional = build_generation_input(LARGE_CHECKBOX_TASK, self.page, REMOVE_SLOT_CONSTRAINTS, route)
        bypass = build_generation_input(LARGE_CHECKBOX_TASK, self.page, REMOVE_TEMPLATE)
        self.assertEqual(program.skeleton_sha256, guided.skeleton_sha256)
        self.assertEqual(program.skeleton_sha256, optional.skeleton_sha256)
        payload = json.loads(guided.messages[-1].content)
        self.assertEqual(payload["template"], json.loads(self.checkbox.skeleton))
        self.assertNotIn("Ada", guided.messages[-1].content)
        self.assertEqual(json.loads(guided.messages[1].content), planner_input(
            LARGE_CHECKBOX_TASK, catalog_screen(LARGE_CHECKBOX_TASK, self.page)))
        bound, unbound = json.loads(program.raw), json.loads(optional.raw)
        self.assertEqual(bound["steps"], unbound["steps"])
        self.assertEqual([slot["value"] for slot in bound["slots"].values()], ["Ada", "Eda"])
        self.assertTrue(all("value" not in slot for slot in unbound["slots"].values()))
        context = understand_task(self.page)
        diagnostics = validate_plan(encode_candidate(optional.raw, dsl_version=WORKFLOW_DSL_VERSION), context)
        self.assertIn("missing_slot", [issue.code for issue in diagnostics.issues])

        fallback_route = prepare_template_route(LARGE_CHECKBOX_TASK, self.page, self.library, settings,
                                                 lambda *_: (Fraction(0),))
        fallback = build_generation_input(LARGE_CHECKBOX_TASK, self.page, FULL, fallback_route)
        self.assertEqual(fallback.messages, bypass.messages)
        self.assertEqual(len(bypass.messages), 2)

    def test_settings_bind_exact_library_and_model(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            document = config_document(self.library, Fraction(1, 10), Fraction(7, 10))
            write_json(path, document)
            settings = load_settings(path, self.library)
            self.assertEqual((settings.gamma, settings.threshold), (Fraction(1, 10), Fraction(7, 10)))
            write_json(path, document | {"library_sha256": "other"})
            with self.assertRaisesRegex(ValueError, "模板库"):
                load_settings(path, self.library)

    def test_maximum_of_description_and_examples_is_clipped(self):
        class Vector:
            def __matmul__(self, similarity):
                return similarity

        scorer = MiniLMSemantic.__new__(MiniLMSemantic)
        scorer._embeddings = Mock(return_value=(Vector(),))
        scorer.embeddings = {self.checkbox.template.description: 0.2, self.checkbox.examples[0]: 0.75,
                             self.checkbox.examples[1]: -0.5, self.spinner.template.description: 1.001,
                             self.spinner.examples[0]: 0.4, self.paragraph.template.description: -0.3,
                             self.paragraph.examples[0]: -0.2}
        actual = scorer(self.page.instruction, self.library.templates)
        self.assertEqual(actual, (Fraction(3, 4), Fraction(0), Fraction(1)))
        scorer._embeddings.assert_called_once_with((self.page.instruction,))


if __name__ == "__main__":
    unittest.main()
