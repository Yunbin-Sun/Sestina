import importlib
import json
import math
import pkgutil
import sys
import unittest
from collections import Counter
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import tgvp
from tgvp import (
    projection,
    openapps,
    original_validation,
    kbs_openapps_plans,
    kbs_plans,
    skill_adapter,
)
from tgvp.miniwob_env import PageView, Control, LARGE_CHECKBOX_TASK
from tgvp.fences import strip_fence
from tgvp.template_retrieval import load_settings, load_library, prepare_template_route


class OfflineAudit(unittest.TestCase):
    def setUp(self):
        self.page = PageView(
            0,
            "Select Ada and click Submit.",
            (
                Control(1, "target_checkbox", "Ada", False),
                Control(2, "submit_button", "Submit"),
            ),
        )

    def test_imports(self):
        for mod in pkgutil.iter_modules(tgvp.__path__):
            importlib.import_module("tgvp." + mod.name)
        self.assertEqual(Path(tgvp.__file__).parent, ROOT / "src/tgvp")

    def test_hit_and_fallback(self):
        lib = load_library(ROOT / "templates/workflow-library-v2.json")
        settings = load_settings(ROOT / "templates/retrieval.json", lib)

        def route(page):
            return prepare_template_route(
                LARGE_CHECKBOX_TASK,
                page,
                lib,
                settings,
                lambda _, xs: (Fraction(1),) * len(xs),
            )

        good = route(self.page)
        self.assertTrue(good.program_raw)
        self.assertIsNone(
            kbs_plans.plan(LARGE_CHECKBOX_TASK, self.page, good, self.fail)[2]
        )
        page = PageView(0, "Unknown.", self.page.controls)
        self.assertIsNone(route(page).program_raw)
        calls = []

        def fixed(phase, messages):
            calls.append(phase)
            return "{}"

        self.assertEqual(
            kbs_plans.plan(LARGE_CHECKBOX_TASK, page, route(page), fixed)[2],
            "validator_reject",
        )
        self.assertEqual(calls, ["first_draft"])

    def test_projection_and_entropy(self):
        raw = '[{"action":"check","role":"target_checkbox","label":"Ada"},{"action":"click"}]'
        l, s = projection.project_mini(LARGE_CHECKBOX_TASK, self.page, "free_json", raw)
        self.assertTrue(l)
        self.assertIsNone(s)
        self.assertIsNone(projection.entropy([l]))
        self.assertEqual(projection.entropy([l, l]), 0)
        self.assertAlmostEqual(projection.scheduled_entropy(Counter([l, l]), 4), 1.5)
        self.assertAlmostEqual(projection.scheduled_entropy(Counter(), 5), math.log2(5))

    def test_openapps(self):
        goal = "How much for the order containing 'Tea'? Reply with the amount."
        intent, values = openapps.public_slots(goal)
        page = PageView(0, goal, (Control(1, "app", "OpenShop"),))
        raw = json.dumps(openapps.fill_slots(openapps.template(intent), values))
        self.assertEqual(original_validation.validate(raw, page)[2].decision, "accept")
        session = SimpleNamespace(
            goal=goal,
            public_state=lambda: {},
            observe=lambda: page,
            deadline=math.inf,
            specs=openapps.SPECS,
            public_actions=openapps.PUBLIC_ACTIONS,
        )
        self.assertTrue(
            kbs_openapps_plans.collect("tgvp", session, self.fail)["delivered"]
        )
        a, b = projection.project_openapps(raw, "dsl")
        self.assertTrue(a)
        self.assertEqual(a, b)
        self.assertTrue(
            projection.project_openapps(
                '[{"action":"click","target":"app","label":"OpenShop","note":"extra"}]',
                "free_json",
            )[0]
        )
        self.assertIsNone(
            projection.project_openapps(
                '[{"action":"click","target":"app","label":"OpenShop","note":"extra"}]',
                "free_json",
            )[1]
        )

    def test_fence_is_opt_in_and_lossless(self):
        text = '  {"k":1,"k":2}  '
        wrapped = "```json\n" + text + "\n```"
        self.assertEqual(strip_fence(wrapped), text)
        for other in [
            text,
            "prefix " + wrapped,
            wrapped + " trailing",
            wrapped + "\n" + wrapped,
        ]:
            self.assertEqual(strip_fence(other), other)
        with self.assertRaises(ValueError):
            kbs_openapps_plans.check_reply("first_draft", wrapped)
        with self.assertRaises(ValueError):
            kbs_openapps_plans.check_reply("first_draft", strip_fence(wrapped))

    def test_wrong_source_does_not_require_type_failure(self):
        goal = "How much for the order containing 'Tea'? Reply with the amount."
        intent, values = openapps.public_slots(goal)
        doc = openapps.fill_slots(openapps.template(intent), values)
        doc["slots"]["item"]["value"] = "Paid total | Coffee"
        page = PageView(0, goal, (Control(1, "app", "OpenShop"),))
        raw = json.dumps(doc)
        self.assertTrue(projection.project_openapps(raw, "dsl")[0])
        self.assertIn(
            "wrong_source",
            {i.code for i in original_validation.validate(raw, page)[2].issues},
        )
        self.assertIn(
            "wrong_source",
            {
                i.code
                for i in kbs_openapps_plans.validate(raw, page, openapps.SPECS)[
                    2
                ].issues
            },
        )

    def test_skill_allowlist(self):
        self.assertIn("read_message", skill_adapter.prompt("task", "{}")[1].content)
        with self.assertRaises(ValueError):
            skill_adapter.dispatch_skill(
                "async def act(page):\n    await unknown(page)", {}
            )
