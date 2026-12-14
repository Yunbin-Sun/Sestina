"""根据任务指令与公开首屏证据验证候选计划。"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import re
from typing import AbstractSet, Literal

from .miniwob_env import ActionError
from .miniwob_execute import bind_visible_target
from .plan import EncodedCandidate
from .plan_dsl import (
    ACTION_SPECS, CASE_SOURCE, INTEGER_OPS, LEGACY_ACTION_SPECS, LEGACY_PAGE_FIELDS, PAGE_FIELDS, RESULT_RANK, WORKFLOW_DSL_VERSION,
    Expression, JSONValue, Operation, OutputRef, SlotRef, Step, field_path,
)
from .template_planning import TaskContext


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    code: str
    severity: Literal["error", "warning"]
    path: str
    step_id: str | None
    evidence: dict[str, JSONValue]


@dataclass(frozen=True, slots=True)
class ValidationResult:
    decision: Literal["accept", "accept_with_warning", "revise", "reject"]
    issues: tuple[ValidationIssue, ...]


_INTEGER_TYPES = ("int", "positive_int", "nonnegative_int")
_LIST_TYPES = ("text_list", "result_list", "page_number_list")
_COMPARISONS = ("lt", "le", "gt", "ge")
VALIDATOR_VERSION = "tgvp-validator-v2"
WORKFLOW_VALIDATOR_VERSION = "tgvp-validator-v3"
LEGACY_VALIDATOR_VERSION = "tgvp-validator-v1"


@dataclass(frozen=True, slots=True)
class _Value:
    kind: str
    known: JSONValue = None

    def matches(self, expected: str) -> bool:
        if self.kind in _INTEGER_TYPES and expected in _INTEGER_TYPES:
            if self.known is None:
                return True
            return expected == "int" or self.known >= (1 if expected == "positive_int" else 0)
        return self.kind == expected


def _reachable(entries: dict[str, list[dict[str, str]]], exclude: AbstractSet[str] = frozenset()) -> set[str]:
    """一条入口的所有前置均已到达，该步才可能启动。"""
    reached = set()
    while True:
        ready = {step for step, alternatives in entries.items() if step not in reached and step not in exclude
                 and any(requirements.keys() <= reached for requirements in alternatives)}
        if not ready:
            return reached
        reached.update(ready)


def validate_plan(encoded: EncodedCandidate, context: TaskContext, *, version: str | None = None) -> ValidationResult:
    """验证 M01 保留的候选，并返回 M06 可记录和用于修订的反馈。"""
    if version is None:
        version = WORKFLOW_VALIDATOR_VERSION if encoded.dsl_version == WORKFLOW_DSL_VERSION else VALIDATOR_VERSION
    if version not in (WORKFLOW_VALIDATOR_VERSION, VALIDATOR_VERSION, LEGACY_VALIDATOR_VERSION):
        raise ValueError(f"不支持的验证器版本：{version}")
    plan = encoded.candidate
    if (issue := encoded.issue) is not None:
        path = issue.path or ""
        parts = path.split("/")
        step_id = plan.steps[int(parts[2])].id if plan and parts[1:2] == ["steps"] and len(parts) > 2 else None
        evidence = {"stage": issue.stage, "detail": issue.message}
        if issue.line is not None:
            evidence.update(line=issue.line, column=issue.column)
        code = "missing_slot" if issue.code == "unknown_guard_slot" else issue.code
        return ValidationResult("reject" if plan is None else "revise", (
            ValidationIssue(code, "error", path, step_id, evidence),
        ))
    if plan is None:
        return ValidationResult("reject", (
            ValidationIssue("missing_candidate", "error", "", None, {"detail": "No parsed candidate"}),
        ))

    issues: dict[tuple[str, str, str | None], ValidationIssue] = {}

    def report(code: str, path: str, step_id: str | None, **evidence: JSONValue) -> None:
        severity = "warning" if code == "unrecognized_instruction" else "error"
        issues.setdefault((code, path, step_id), ValidationIssue(code, severity, path, step_id, evidence))

    steps = {step.id: step for step in plan.steps}
    positions = {step.id: f"/steps/{index}" for index, step in enumerate(plan.steps)}
    entries: dict[str, list[dict[str, str]]] = {}
    result_page_sources: dict[str, list[str | None]] = {}
    checked_slots: dict[str, _Value | None] = {}
    labels: dict[str, set[str]] = defaultdict(set)
    by_role: dict[str, set[str]] = defaultdict(set)
    first = context.first_screen

    def read_slot(name: str, path: str, step_id: str) -> _Value | None:
        slot = plan.slots.get(name)
        if slot is None:
            report("missing_slot", path, step_id, slot=name, detail="Slot is not declared")
            return None
        if name in checked_slots:
            return checked_slots[name]
        value_path = field_path("/slots", name) + "/value"
        value = slot.value
        checked_slots[name] = None
        if value is None:
            report("missing_slot", value_path, step_id, slot=name, use=path)
            return None
        kind = {str: "text", bool: "bool", int: "int"}.get(type(value))
        if isinstance(value, list):
            if slot.type == "text_list" and all(isinstance(item, str) for item in value):
                kind = "text_list"
            elif slot.type == "page_number_list" and all(type(item) is int and item > 0 for item in value):
                kind = "page_number_list"
        if kind is None or not _Value(kind, value).matches(slot.type):
            report("incompatible_binding", value_path, step_id, expected=slot.type, actual=value)
            return None
        checked_slots[name] = _Value(slot.type, value)
        if version == WORKFLOW_VALIDATOR_VERSION and slot.semantic_role in ("target_value", "word_index", "target_name"):
            if slot.semantic_role in context.slots and value != context.slots[slot.semantic_role]:
                report("task_mismatch", value_path, step_id, expected=context.slots[slot.semantic_role], actual=value)
        if context.intent == "search_and_open_result" and slot.semantic_role == RESULT_RANK:
            if type(value) is not int or value != context.slots["rank"]:
                report("task_mismatch", value_path, step_id, expected=context.slots["rank"],
                       actual=value, instruction=context.instruction)
        return checked_slots[name]

    def has_rank_binding(expr: Expression, sources: tuple[str, ...],
                         visiting: frozenset[tuple[str, str]] = frozenset()) -> bool:
        if isinstance(expr, SlotRef):
            slot = plan.slots.get(expr.name)
            return slot is not None and slot.semantic_role == RESULT_RANK
        if isinstance(expr, Operation):
            return any(has_rank_binding(arg, sources, visiting) for arg in expr.args)
        if isinstance(expr, OutputRef) and len(expr.path) == 1:
            # 沿标量或选页来源追溯名次，循环引用本身不能作为依据。
            for source in sources if expr.source == CASE_SOURCE else (expr.source,):
                key = (source, expr.path[0])
                producer = steps[source]
                output = producer.outputs.get(expr.path[0])
                if key in visiting or output is None:
                    return False
                if output.value is None:
                    if output.type != "page_view" or not selection_uses_rank(producer, visiting | {key}):
                        return False
                elif not has_rank_binding(output.value, tuple(c.source for c in producer.cases), visiting | {key}):
                    return False
            return True
        return False

    def selection_uses_rank(step: Step, visiting: frozenset[tuple[str, str]] = frozenset()) -> bool:
        # 名次可决定页码、分支或页内索引。单独的页内常量不代表全局名次。
        for case in step.cases or (None,):
            sources = (case.source,) if case else ()
            if case and has_rank_binding(case.when, sources, visiting):
                continue
            if not any(has_rank_binding(step.inputs[name], sources, visiting)
                       for name in ("index", "number", "page") if name in step.inputs):
                return False
        return True

    def infer(expr: Expression, path: str, step_id: str, sources: tuple[str, ...],
              fixed: dict[str, str] | None) -> _Value | None:
        if isinstance(expr, SlotRef):
            return read_slot(expr.name, f"{path}/slot", step_id)
        if isinstance(expr, OutputRef):
            output_name, *fields = expr.path
            kinds = set()
            for source in sources if expr.source == CASE_SOURCE else (expr.source,):
                output = steps[source].outputs.get(output_name)
                kind = output.type if output else None
                if fields:
                    fields_spec = PAGE_FIELDS if version == WORKFLOW_VALIDATOR_VERSION else LEGACY_PAGE_FIELDS
                    kind = fields_spec.get(fields[0]) if kind == "page_view" and len(fields) == 1 else None
                if kind is None:
                    report("invalid_reference", f"{path}/ref", step_id, source_step=source,
                           output_path=list(expr.path))
                    return None
                kinds.add(kind)
            if len(kinds) != 1:
                report("incompatible_binding", f"{path}/ref", step_id, source_steps=list(sources),
                       actual=sorted(kinds), detail="Branch outputs need a compatible type")
                return None
            if fixed is not None and expr.source != CASE_SOURCE:
                fixed.setdefault(expr.source, f"{path}/ref/0")
            return _Value(kinds.pop())
        if isinstance(expr, Operation):
            if expr.op in ("contains", "not", "eq", "concat"):
                kinds = {"contains": ("text_list", "text"), "not": ("bool",), "eq": ("int", "int"),
                         "concat": ("text", "text")}[expr.op]
                operands = [check_expression(arg, f"{path}/args/{i}", step_id, sources, fixed, (kind,))
                            for i, (arg, kind) in enumerate(zip(expr.args, kinds))]
                if any(x is None for x in operands):
                    return None
                if expr.op == "concat":
                    known = "".join(x.known for x in operands) if all(x.known is not None for x in operands) else None
                    return _Value("text", known)
                if any(x.known is None for x in operands):
                    return _Value("bool")
                values = [x.known for x in operands]
                if expr.op == "not":
                    return _Value("bool", not values[0])
                return _Value("bool", values[1] in values[0] if expr.op == "contains" else values[0] == values[1])
            expected = _LIST_TYPES if expr.op == "count" else ("bool",) if expr.op == "and" else ("int",)
            args = [check_expression(arg, f"{path}/args/{index}", step_id, sources, fixed, expected)
                    for index, arg in enumerate(expr.args)]
            if None in args:
                return None
            values = [arg.known for arg in args]
            kind = "bool" if expr.op == "and" or expr.op in _COMPARISONS else "int"
            if expr.op in ("mod", "ceil_div") and values[1] == 0:
                report("incompatible_binding", f"{path}/args/1", step_id, operator=expr.op,
                       expected="nonzero divisor", actual=0)
                return None
            if any(value is None for value in values):
                return _Value(kind)
            if expr.op == "and":
                return _Value(kind, all(values))
            if expr.op == "count":
                return _Value(kind, len(values[0]))
            return _Value(kind, INTEGER_OPS[expr.op](*values))
        return _Value({str: "text", bool: "bool", int: "int"}[type(expr)], expr)

    def check_expression(expr: Expression, path: str, step_id: str, sources: tuple[str, ...],
                         fixed: dict[str, str] | None, expected: tuple[str, ...]) -> _Value | None:
        actual = infer(expr, path, step_id, sources, fixed)
        if actual is not None and not any(actual.matches(kind) for kind in expected):
            report("incompatible_binding", path, step_id, expected=" or ".join(expected),
                   actual=actual.kind, value=actual.known)
            return None
        return actual

    for step in plan.steps:
        path = positions[step.id]
        by_role[step.role].add(step.id)
        fixed = {source: f"{path}/after/{index}" for index, source in enumerate(step.after)}
        sources = tuple(dict.fromkeys(case.source for case in step.cases))
        branches = []
        for index, case in enumerate(step.cases):
            branch_path = f"{path}/cases/{index}"
            condition = check_expression(case.when, f"{branch_path}/when", step.id, (case.source,), None, ("bool",))
            if case.source == step.id and not case.repeat:
                report("invalid_order", f"{branch_path}/from", step.id, source_step=case.source,
                       detail="A self-loop must declare repeat")
            elif condition is None or condition.known is not False:
                branches.append((case.source, f"{branch_path}/from"))

        specs = ACTION_SPECS if version == WORKFLOW_VALIDATOR_VERSION else LEGACY_ACTION_SPECS
        spec = specs.get((step.action, step.role))
        inputs = {}
        if spec is None:
            report("unsupported_action", f"{path}/action", step.id, action=step.action, role=step.role)
        else:
            for name in sorted(step.inputs.keys() ^ spec.inputs.keys()):
                report("invalid_input", field_path(f"{path}/inputs", name), step.id,
                       expected=sorted(spec.inputs), actual=sorted(step.inputs))
            for name in sorted(step.inputs.keys() & spec.inputs.keys()):
                if value := check_expression(step.inputs[name], field_path(f"{path}/inputs", name),
                                             step.id, sources, fixed, (spec.inputs[name],)):
                    inputs[name] = value.known
            for name, output in step.outputs.items():
                output_path = field_path(f"{path}/outputs", name)
                expected = spec.outputs.get(name)
                if expected != output.type:
                    report("invalid_output", f"{output_path}/type", step.id, expected=expected, actual=output.type)
                elif (output.value is None) != (expected == "page_view" or (step.role == "paragraph" and name == "word")):
                    report("invalid_output", f"{output_path}/value", step.id, output_type=output.type,
                           detail="Browser observations have no value expression; computed outputs require one")
                elif output.value is not None:
                    check_expression(output.value, f"{output_path}/value", step.id, sources, fixed, (expected,))

            # 后续页上的控件由 M02 用实际页面匹配。
            label = inputs.get("label")
            if "page" not in spec.inputs and (step.role != "target_checkbox" or isinstance(label, str)):
                selector = {"label": label} if step.role == "target_checkbox" else {}
                location = f"{path}/inputs/label" if selector else f"{path}/role"
                try:
                    bind_visible_target(step.role, selector, first)
                except ActionError as error:
                    report(error.code, location, step.id, page_sequence=first.sequence, role=step.role,
                           selector=selector, detail=str(error))
            if step.role == "target_checkbox" and isinstance(label, str):
                labels[label].add(step.id)
            if version == WORKFLOW_VALIDATOR_VERSION:
                field = {"username_field": ("text", "username"), "password_field": ("text", "password"),
                         "tree_item": ("label", "target_name"), "paragraph": ("index", "word_index")}.get(step.role)
                if field and field[1] in context.slots:
                    actual = inputs.get(field[0])
                    if actual is not None and actual != context.slots[field[1]]:
                        report("task_mismatch", f"{path}/inputs/{field[0]}", step.id,
                               expected=context.slots[field[1]], actual=actual)
                if step.role == "answer_field" and context.intent == "find_word" and isinstance(inputs.get("text"), str):
                    paragraph = next((c.label for c in first.controls if c.role == "paragraph"), "")
                    words = paragraph.split()
                    index = context.slots["word_index"]
                    if 1 <= index <= len(words) and re.sub(r"[^a-zA-Z0-9]", "", inputs["text"]) != re.sub(r"[^a-zA-Z0-9]", "", words[index-1]):
                        report("task_mismatch", f"{path}/inputs/text", step.id, detail="Answer disagrees with the visible word at the requested index")
            if context.intent == "search_and_open_result" and step.role == "search_box" and "text" in inputs:
                if inputs["text"] != context.slots["query"]:
                    report("task_mismatch", f"{path}/inputs/text", step.id, expected=context.slots["query"],
                           actual=inputs["text"], instruction=context.instruction)
            if context.intent == "search_and_open_result" and step.role == "result_link" and "index" in inputs:
                index_path = f"{path}/inputs/index"
                if not selection_uses_rank(step):
                    report("unbound_result_rank", index_path, step.id,
                           expected_role=RESULT_RANK, expected=context.slots["rank"],
                           detail="Reference the task rank slot when selecting the result or its page. "
                                  "Integer literals in formulas are constants.")
                elif type(step.inputs["index"]) is int and isinstance(page := step.inputs.get("page"), OutputRef):
                    # 搜索动作返回首页，此时页内索引就是全局名次。
                    page_sources = sources if page.source == CASE_SOURCE else (page.source,)
                    if (all(steps[s].role == "search_button" for s in page_sources)
                            and (not step.cases or branches) and inputs["index"] != context.slots["rank"]):
                        report("task_mismatch", index_path, step.id, expected=context.slots["rank"],
                               actual=inputs["index"], instruction=context.instruction)

        entries[step.id] = [{source: pointer} | fixed for source, pointer in branches] if step.cases else [fixed]
        if step.role == "result_link" and isinstance(page := step.inputs.get("page"), OutputRef):
            result_page_sources[step.id] = ([source for source, _ in branches] if page.source == CASE_SOURCE
                                            else [page.source] * len(entries[step.id]))

    reached = _reachable(entries)
    for step_id, alternatives in entries.items():
        if step_id not in reached:
            blockers = {source: path for branch in alternatives for source, path in branch.items()
                        if source not in reached}
            location = next(iter(blockers.values()), f"{positions[step_id]}/cases")
            report("invalid_order", location, step_id, waiting_for=sorted(blockers),
                   detail="No entry can start with the available prerequisites")

    if context.intent == "select_checkboxes":
        targets = set(context.slots["targets"])
        submits = by_role["submit_button"]
        if not submits:
            report("task_mismatch", "/steps", None, expected_role="submit_button", instruction=context.instruction)
        for label in sorted(labels.keys() - targets):
            for step_id in sorted(labels[label]):
                report("task_mismatch", f"{positions[step_id]}/inputs/label", step_id,
                       actual=label, expected=sorted(targets), instruction=context.instruction)
        if missing := sorted(targets - labels.keys()):
            report("task_mismatch", "/steps", None, missing_targets=missing, instruction=context.instruction)
        for label in sorted(targets & labels.keys()):
            for step_id in sorted(submits & _reachable(entries, labels[label])):
                report("invalid_order", f"{positions[step_id]}/after", step_id,
                       required_targets=sorted(targets), detail="Submit can start before all required checks")
    elif context.intent == "search_and_open_result":
        missing_roles = [role for role in ("search_box", "search_button", "result_link") if not by_role[role]]
        if missing_roles:
            report("task_mismatch", "/steps", None, missing_roles=missing_roles, instruction=context.instruction)
        if by_role["search_box"]:
            for step_id in sorted(by_role["search_button"] & _reachable(entries, by_role["search_box"])):
                report("invalid_order", f"{positions[step_id]}/after", step_id, required_role="search_box",
                       detail="Search can start before entering the query")
        if version != LEGACY_VALIDATOR_VERSION and not issues:
            navigation = reached & (by_role["page_number"] | by_role["next_page"])
            result_steps = sorted(by_role["result_link"] & reached)
            uses_navigated_page = False
            stale = False
            for step_id in result_steps:
                # 只有点击目标的 page 引用决定当前页。索引公式仍可读取首页容量。
                for source, entry in zip(result_page_sources[step_id], entries[step_id]):
                    uses_navigated_page |= source in navigation
                    # 路径上必经一次翻页，且翻页本身依赖被引用的旧页面。
                    newer = navigation - _reachable(entries, {source})
                    for nav in sorted(newer - {source}):
                        if entry.keys() <= _reachable(entries, {nav}):
                            continue
                        stale = True
                        report("stale_result_page", f"{positions[step_id]}/inputs/page", step_id,
                               page_source=source, navigation_step=nav,
                               detail="After navigation, bind result_link.page to the page_view returned by "
                                      "that navigation (or $from.page on the selected branch). "
                                      "The first page may still supply capacity for the index calculation.")
                        break
            # 首屏尚无结果页容量；当名次可能跨页，计划必须有到后续页点击的路径。
            if result_steps and context.slots["rank"] > 1 and not (uses_navigated_page or stale):
                step_id = result_steps[0]
                report("missing_pagination", f"{positions[step_id]}/inputs/page", step_id,
                       rank=context.slots["rank"],
                       detail="This plan can only click on the first results page. If the rank exceeds its "
                              "capacity, navigate to the calculated target page, then click the local index "
                              "using the page_view returned by navigation. Retain a first-page route when it fits.")
    elif context.intent in ("login", "find_word", "adjust_spinner", "find_tree_item") and version == WORKFLOW_VALIDATOR_VERSION:
        required = {"login": ("username_field", "password_field", "submit_button"),
                    "find_word": ("answer_field", "submit_button"), "adjust_spinner": ("submit_button",),
                    "find_tree_item": ("tree_item",)}[context.intent]
        for role in required:
            if not by_role[role]:
                report("task_mismatch", "/steps", None, expected_role=role)
        if context.intent in ("login", "find_word"):
            for role in required[:-1]:
                for submit in by_role["submit_button"] & _reachable(entries, by_role[role]):
                    report("invalid_order", f"{positions[submit]}/after", submit, required_role=role)
        elif context.intent == "find_tree_item" and context.slots["target_name"] not in first.tree_labels and not by_role["folder_toggle"]:
            report("task_mismatch", "/steps", None, detail="Target is hidden and no folder expansion is declared")
        elif context.intent == "adjust_spinner" and any(c.role == "spinner" for c in first.controls):
            delta = context.slots["target_value"] - first.spinner_value
            direction = "spinner_up" if delta > 0 else "spinner_down"
            if delta and not by_role[direction]:
                report("task_mismatch", "/steps", None, expected_role=direction)
            for submit in by_role["submit_button"]:
                if delta and not (steps[submit].cases or steps[submit].after):
                    report("invalid_order", f"{positions[submit]}/after", submit, required_role=direction)
    else:
        report("unrecognized_instruction", "", None, instruction=context.instruction)

    ordered = tuple(sorted(issues.values(), key=lambda issue: (issue.path, issue.code, issue.step_id or "")))
    if any(issue.severity == "error" for issue in ordered):
        return ValidationResult("revise", ordered)
    return ValidationResult("accept_with_warning" if ordered else "accept", ordered)
