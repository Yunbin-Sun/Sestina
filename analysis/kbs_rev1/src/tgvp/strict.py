"""在冻结草稿上应用第一版判读规则中可确定编码的条款。"""

import json

from tgvp.miniwob_env import CHECKBOX_TASKS, NATIVE_ACTION_PORTS, SEARCH_TASK
from tgvp.plan_adaptation import _ANNOTATIONS, _KEYS, interpret_plan
from tgvp.plan_dsl import CandidateError, SlotRef, WORKFLOW_DSL_VERSION, _ObjectPairs, _unpack_json, field_path
from tgvp.plan_structure import encode_structure


PAGE_DESCRIPTIONS = {
    "page_view", "the page returned by search", "the page_view returned by search_button",
    "the search results page",
}


def review_encoding(raw, style, task, page, old):
    """返回新判定及原稿字段位置。仍无法映射到冻结图的语法保留原因。"""
    def uncodable(reason, path):
        return {**old, "status": "uncodable", "reason": reason,
                "structure_class": None, "value_structure_class": None}, {path: reason}

    if style == "dsl":
        if old["status"] == "encoded":
            plan = interpret_plan(raw, format=style, task=task, first_page=page,
                                  dsl_version=WORKFLOW_DSL_VERSION).candidate
            for i, step in enumerate(plan.steps):
                label = step.inputs.get("label")
                if (step.action == "check" and step.role == "target_checkbox" and isinstance(label, SlotRef)
                        and (slot := plan.slots.get(label.name)) and isinstance(slot.value, list)
                        and len(slot.value) > 1):
                    return uncodable("list_bound_to_single_checkbox", f"/steps/{i}/inputs/label")
        return old, {}

    try:
        document = _unpack_json(json.loads(raw, object_pairs_hook=_ObjectPairs))
    except (CandidateError, json.JSONDecodeError):
        return old, {}
    root = ""
    if isinstance(document, dict):
        members = [(key, val) for key, val in document.items() if key not in _ANNOTATIONS]
        if len(members) != 1:
            return old, {}
        (key, steps), = members
        root = field_path(root, key)
    else:
        steps = document
    if not isinstance(steps, list):
        return old, {}

    edits = {}
    for i, step in enumerate(steps):
        path = field_path(root, i)
        if isinstance(step, str) and step.strip().casefold() in {"click", "press"}:
            return uncodable("missing_click_target", path)
        if not isinstance(step, dict) or not isinstance(inputs := step.get("inputs", {}), dict):
            continue
        fields = {_KEYS.get(key): val for key, val in (*step.items(), *inputs.items()) if key in _KEYS}
        if (isinstance(action := fields.get("action"), str) and action.casefold() in {"click", "press"}
                and not fields.get("role") and not fields.get("label")):
            return uncodable("missing_click_target", path)
        if (task in CHECKBOX_TASKS and fields.get("action") in ("check", "select", "tick")
                and isinstance(label := step.get("target_checkbox"), str) and label and "label" not in fields):
            step["label"] = step.pop("target_checkbox")
            edits[f"{path}/target_checkbox"] = "explicit_checkbox_label"
        if task == SEARCH_TASK and fields.get("role") in ("result_link", "page_number", "next_page"):
            page_fields = [(source, parent) for source, parent in ((step, path), (inputs, f"{path}/inputs"))
                           if "page" in source]
            if len(page_fields) == 1:
                (source, parent), = page_fields
                if isinstance(value := source.get("page"), str) and value.casefold() in PAGE_DESCRIPTIONS:
                    edits[f"{parent}/page"] = "unique_search_page_source"
                    del source["page"]

    if not edits and (task != SEARCH_TASK or old["status"] != "encoded"):
        return old, {}
    code = json.dumps(document, ensure_ascii=False) if edits else raw
    plan = interpret_plan(code, format=style, task=task, first_page=page, allow_output_declarations=True)
    if plan.issue:
        return old, {}
    specs = NATIVE_ACTION_PORTS[task]
    if task == SEARCH_TASK:
        page_steps = []
        for i, step in enumerate(plan.candidate.steps):
            if specs[step.action, step.role].inputs.get("page") == "page_view":
                if not page_steps:
                    return uncodable("missing_page_source", plan.evidence[f"/steps/{i}"])
                if len(page_steps) != 1:
                    return uncodable("ambiguous_page_source", plan.evidence[f"/steps/{i}"])
                if edits:
                    edits[plan.evidence[f"/steps/{page_steps[0]}"]] = "unique_page_producer"
            if "page" in step.outputs:
                page_steps.append(i)
    if not edits:
        return old, {}
    encoded = encode_structure(plan.candidate, raw=code, action_specs=specs, evidence=plan.evidence)
    if encoded.issue:
        return old, {}
    return {**old, "status": "encoded", "reason": None, "structure_class": encoded.structure_class,
            "value_structure_class": encoded.value_structure_class}, edits
