"""实验一的组别、中性模型输入和未绑定模板表示。"""

import json
from dataclasses import asdict

from .miniwob_env import TreeItem
from .plan_dsl import ACTION_SPECS, PAGE_FIELDS, RESULT_RANK_ROLES, WORKFLOW_DSL_VERSION
from .provider import Message


DESIGN_VERSION = "instantiation-v1"
REGISTRATION_FILE = "正式设计/主实验1.1/运行登记.json"
GUIDED = "template_guided"
COVERED_FAMILIES = frozenset(("click-checkboxes", "find-word", "use-spinner"))
COMPARISONS = (
    ("tgvp", GUIDED, True),
    (GUIDED, "direct", True),
    ("tgvp", "direct", False),
)
GUIDANCE = (
    "Instantiate the selected JSON template as a complete executable plan. Fill its unbound slots using only "
    "the public task and first screen. Preserve its actions, objects, dependencies, conditions, branches and "
    "repeats. If it contains for_each, expand its slot and step once per item in the public target list, "
    "in list order, using distinct IDs. Resolve step_ids to the full list of generated step IDs. "
    "Emit only the executable plan, with no template directives."
)
SYSTEM_PROMPT = (
    f'Return one JSON object with shape {{"version":"{WORKFLOW_DSL_VERSION}","slots":{{}},"steps":[]}}. '
    "Plan from the public instruction and first screen. Use only observable information and declared "
    "runtime outputs. Return JSON only. "
    "Slots map names to objects with role (a string), type and value. Types include text, bool, int, "
    "positive_int, nonnegative_int, text_list and page_number_list. Reserved roles for a global result rank: "
    f"{', '.join(RESULT_RANK_ROLES)}. "
    "Steps are an array of objects with unique id and separate action and role fields from the action table. "
    "Use the exact named inputs for the selected pair. Optional after lists all required predecessor IDs. "
    'Optional cases lists alternative entries of the form {"from":"step_id","when":true}. '
    'An entry from null starts without a source. A case with "repeat":true can re-enter its own step. '
    "A case uses the most recent source. Within a case-driven step, $from represents the selected source. "
    'An input or value expression can be a literal, {"slot":"name"}, {"ref":["step_id","output_name"]}, '
    'or {"op":"operator","args":[]}. Append a field to a page_view reference to read it. '
    "Use only declared outputs. Output declarations have a type and, for computed outputs, a value "
    "expression. A computed output is evaluated before the action. A browser-provided output has no "
    "value and is read after the action. Indices are one-based. Operators: count(list), not(bool), "
    "contains(list, item), and(bool, bool, ...), and binary integer operators add, sub, mod, ceil_div, "
    "lt, le, gt, ge and eq. "
    "Action and role table, and page_view fields: "
    + json.dumps({"actions": [dict(action=action, role=role, **asdict(spec))
                              for (action, role), spec in ACTION_SPECS.items()],
                  "page_fields": PAGE_FIELDS}, sort_keys=True)
)
REVISION_PROMPT = "Return the complete corrected JSON plan using the same interface. Validator diagnostics: "


def unbound_template(template, dsl_version):
    if template.plan_raw is not None:
        plan = json.loads(template.plan_raw)
        if any("value" in plan["slots"][slot.name] for slot in template.required_slots):
            raise ValueError(f"引导模板包含已绑定槽值：{template.id}")
        return plan
    if template.recipe != "check_each_target_then_submit_after_all":
        raise ValueError(f"缺少引导模板的 JSON 展开规则：{template.id}")
    # 对应初始库复选框模板的程序展开。每个勾选独立，提交等待整个展开集合。
    return {
        "version": dsl_version,
        "parameters": {"targets": {"type": "text_list"}},
        "for_each": {
            "in": {"parameter": "targets"}, "item": "target", "index_base": 1,
            "slot": {"name": "target_{index}", "role": "checkbox_label", "type": "text",
                     "value": {"item": "target"}},
            "step": {"id": "check_{index}", "action": "check", "role": "target_checkbox",
                     "inputs": {"label": {"slot": "target_{index}"}}},
        },
        "steps": [{"id": "submit", "action": "click", "role": "submit_button",
                   "after": {"step_ids": "for_each"}}],
    }


def public_messages(settings, page, template=None):
    controls = []
    for control in page.controls:
        visible = dict(role=control.role, label=control.label, value=control.value)
        if isinstance(control, TreeItem):
            visible.update(path=control.path, kind=control.kind, toggle=control.toggle)
        controls.append(visible)
    public = {"instruction": page.instruction, "first_screen": {"controls": controls}}
    messages = (Message("system", settings["system_prompt"]),
                Message("user", json.dumps(public, ensure_ascii=False, sort_keys=True)))
    if template is not None:
        guidance = {"instruction": settings["guidance_prompt"], "template": template}
        messages += (Message("user", json.dumps(guidance, ensure_ascii=False, sort_keys=True)),)
    return messages


def revision_messages(settings, messages, raw, validation):
    feedback = asdict(validation)
    if settings.get("design_version") == DESIGN_VERSION:
        # 保留定位与错误类型，避免验证器的预期动作、依赖和解法进入修订请求。
        feedback = dict(decision=validation.decision, issues=[
            dict(code="task_mismatch" if issue.code in {"missing_pagination", "unbound_result_rank"} else issue.code,
                 severity=issue.severity, path=issue.path, step_id=issue.step_id)
            for issue in validation.issues
        ])
    return messages + (Message("assistant", raw), Message("user", settings["revision_prompt"] +
                         json.dumps(feedback, ensure_ascii=False)))
