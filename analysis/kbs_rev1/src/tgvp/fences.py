"""Remove only a single full outer fence. Preserve the body verbatim."""

import re
from .miniwob_env import Control, PageView
from .plan_dsl import WORKFLOW_DSL_VERSION
from .kbs_plans import _encode
from .plan_adaptation import interpret_plan
from .port_validation import validate_port_plan, PORT_VALIDATOR_VERSION
from .kbs_openapps_validation import validate
from .openapps import SPECS


def strip_fence(raw):
    match = re.fullmatch(
        r"\s*```(?:json)?[ \t]*\r?\n(.*?)\r?\n[ \t]*```\s*", raw, re.I | re.S
    )
    if match and not re.search(r"(?m)^[ \t]*```", match[1]):
        return match[1]
    return raw


def revalidate(case, strip=True):
    raw = strip_fence(case["raw"]) if strip else case["raw"]
    page = PageView(
        0,
        case["goal"],
        tuple(Control(i, **c) for i, c in enumerate(case["controls"], 1)),
    )
    if case["panel"] == "all36":
        return validate(raw, page, SPECS)[2]
    task = case["task"].split("-test-")[0]
    encoded = _encode(
        interpret_plan(
            raw,
            format="dsl",
            task=task,
            first_page=page,
            dsl_version=WORKFLOW_DSL_VERSION,
        )
    )
    return validate_port_plan(
        encoded, task=task, first_screen=page, version=PORT_VALIDATOR_VERSION
    )
