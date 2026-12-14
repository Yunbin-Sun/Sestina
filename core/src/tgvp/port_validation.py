"""验证四项实验的 DSL 候选，诊断依据来自原稿和公开任务。"""

from __future__ import annotations

import json
import operator
from collections import defaultdict
from dataclasses import replace

from .instantiation_comparison import REVISION_PROMPT
from .miniwob_env import (
    LARGE_CHECKBOX_TASK,
    NATIVE_ACTION_PORTS,
    SOFT_CHECKBOX_TASK,
    TABLE_TASK,
    ActionError,
    PageView,
)
from .miniwob_execute import bind_visible_target
from .plan_dsl import (
    INTEGER_OPS,
    PAGE_FIELDS,
    WORKFLOW_DSL_VERSION,
    Expression,
    JSONValue,
    Operation,
    OutputRef,
    SlotRef,
    field_path,
)
from .plan_structure import (
    ActionSpecs,
    PORT_GRAPH_VERSION,
    DataBinding,
    EncodedStructure,
    ExpressionSite,
)
from .plan_validation import ValidationIssue, ValidationResult, _reachable, _Value
from .provider import Message
from .template_planning import understand_task

PORT_VALIDATOR_VERSION = "tgvp-validator-v4"

_SCALAR_TYPES = {str: "text", bool: "bool", int: "int"}
_INTEGER_OPERANDS = (("int",), ("int",))
_OPERATORS = {
    name: ("bool" if name in ("lt", "le", "gt", "ge") else "int", _INTEGER_OPERANDS, evaluate)
    for name, evaluate in INTEGER_OPS.items()
} | {
    "eq": ("bool", _INTEGER_OPERANDS, operator.eq),
    "not": ("bool", (("bool",),), operator.not_),
    "and": ("bool", (), lambda *values: all(values)),
    "contains": ("bool", (("text_list",), ("text",)), operator.contains),
    "concat": ("text", (("text",), ("text",)), operator.add),
    "count": ("int", (("text_list", "page_number_list", "result_list"),), len),
}


def validate_port_plan(
    structure: EncodedStructure, *, task: str, first_screen: PageView, version: str,
    action_specs: ActionSpecs | None = None,
) -> ValidationResult:
    """逐条验证 02 保留的引用、端口和前置，保留原稿位置供复核。"""
    if version != PORT_VALIDATOR_VERSION:
        raise ValueError(f"不支持的端口验证器版本：{version}")
    if (structure.graph_version, structure.dsl_version) != (PORT_GRAPH_VERSION, WORKFLOW_DSL_VERSION):
        raise ValueError("端口验证器需要端口图 v4 和计划 DSL v2")
    if action_specs is None:
        action_specs = NATIVE_ACTION_PORTS[task]
    if issue := structure.issue:
        evidence: dict[str, JSONValue] = {"stage": issue.stage, "detail": issue.message}
        if issue.line is not None:
            evidence.update(line=issue.line, column=issue.column)
        decision = "reject" if issue.stage == "parse" else "revise"
        return ValidationResult(decision, (ValidationIssue(issue.code, "error", issue.path or "", None, evidence),))
    graph = structure.graph
    if graph is None:
        return ValidationResult("reject", (ValidationIssue("missing_candidate", "error", "", None, {}),))

    issues: list[ValidationIssue] = []

    def report(code: str, path: str, step_id: str | None, **evidence: JSONValue) -> None:
        severity = "warning" if code == "unrecognized_instruction" else "error"
        issues.append(ValidationIssue(code, severity, path, step_id, evidence))

    steps = {node.id: node for node in graph.nodes}
    positions = {node.id: f"/steps/{index}" for index, node in enumerate(graph.nodes)}
    specs = {node.id: action_specs.get((node.action, node.role)) for node in graph.nodes}
    bindings: dict[tuple[str, ExpressionSite], list[DataBinding]] = defaultdict(list)
    for edge in graph.bindings:
        bindings[edge.target, edge.site].append(edge)

    def reference_evidence(edge: DataBinding, path: str) -> dict[str, JSONValue]:
        output = field_path(f"{positions[edge.source]}/outputs", edge.output_path[0])
        proof = {"source_step": edge.source, "output_path": list(edge.output_path),
                 "producer_port": output, "consumer_reference": f"{path}/ref", "case": edge.via_case}
        if edge.via_case is not None:
            proof["branch_source"] = f"{positions[edge.target]}/cases/{edge.via_case}/from"
        return proof

    fixed: dict[str, dict[str, str]] = defaultdict(dict)
    guard_dependencies: dict[tuple[str, int | None], dict[str, str]] = defaultdict(dict)
    checked_slots: dict[str, _Value | None] = {}

    def check_expression(
        expr: Expression, step_id: str, path: str, site: ExpressionSite, expected: tuple[str, ...],
    ) -> _Value | None:
        if isinstance(expr, OutputRef):
            kinds = []
            edges = bindings[step_id, site]
            for edge in edges:
                proof = reference_evidence(edge, path)
                output, *fields = edge.output_path
                producer = specs[edge.source]
                public_type = producer.outputs.get(output) if producer is not None else None
                if not edge.output_declared or public_type is None:
                    report("invalid_reference", f"{path}/ref/1", step_id, **proof)
                    continue
                if fields and (public_type != "page_view" or len(fields) != 1 or fields[0] not in PAGE_FIELDS):
                    report("invalid_reference", f"{path}/ref/2", step_id, **proof)
                    continue
                if site.kind == "guard":
                    guard_dependencies[step_id, site.case].setdefault(edge.source, f"{path}/ref/0")
                elif edge.via_case is None:
                    fixed[step_id].setdefault(edge.source, f"{path}/ref/0")
                actual = edge.source_type
                # 直接端口传值检查声明相等，运算符的操作数沿用 DSL 的值类型规则。
                compatible = actual is not None and (
                    any(_Value(actual).matches(kind) for kind in expected) if site.arguments else actual in expected
                )
                if not compatible:
                    report("incompatible_binding", f"{path}/ref", step_id, actual=actual,
                           expected=" or ".join(expected), check="operand_type" if site.arguments else "port_type",
                           **proof)
                    continue
                kinds.append(actual)
            if len(set(kinds)) > 1:
                report("incompatible_binding", f"{path}/ref", step_id, actual=sorted(set(kinds)),
                       detail="Branch outputs must have a consistent type")
                return None
            return _Value(kinds[0]) if kinds and len(kinds) == len(edges) else None

        if isinstance(expr, SlotRef):
            slot = graph.slots.get(expr.name)
            if slot is None:
                report("missing_slot", f"{path}/slot", step_id, slot=expr.name)
                return None
            if expr.name not in checked_slots:
                value_path = field_path("/slots", expr.name) + "/value"
                value = slot.value
                kind = _SCALAR_TYPES.get(type(value))
                if isinstance(value, list) and (
                    (slot.type == "text_list" and all(isinstance(item, str) for item in value))
                    or (slot.type == "page_number_list" and all(type(item) is int and item > 0 for item in value))
                ):
                    kind = slot.type
                checked_slots[expr.name] = None
                if value is None:
                    report("missing_slot", value_path, step_id, slot=expr.name, use=path)
                elif kind is None or not _Value(kind, value).matches(slot.type):
                    report("incompatible_binding", value_path, step_id, expected=slot.type, actual=value, use=path)
                else:
                    checked_slots[expr.name] = _Value(slot.type, value)
            result = checked_slots[expr.name]
        elif isinstance(expr, Operation):
            kind, operands, evaluate = _OPERATORS[expr.op]
            if expr.op == "and":
                operands = (("bool",),) * len(expr.args)
            args = [check_expression(arg, step_id, f"{path}/args/{index}",
                                     replace(site, arguments=(*site.arguments, index)), expected=types)
                    for index, (arg, types) in enumerate(zip(expr.args, operands))]
            if any(arg is None for arg in args):
                return None
            values = [arg.known for arg in args]
            if expr.op in ("mod", "ceil_div") and values[1] == 0:
                report("incompatible_binding", f"{path}/args/1", step_id, expected="nonzero divisor", actual=0)
                return None
            result = _Value(kind, evaluate(*values) if None not in values else None)
        else:
            result = _Value(_SCALAR_TYPES[type(expr)], expr)
        if result is not None and not any(result.matches(kind) for kind in expected):
            report("incompatible_binding", path, step_id, expected=" or ".join(expected),
                   actual=result.kind, value=result.known, check="value_type")
            return None
        return result

    inputs: dict[str, dict[str, JSONValue]] = {}
    by_role: dict[str, set[str]] = defaultdict(set)
    for node in graph.nodes:
        path = positions[node.id]
        spec = specs[node.id]
        if spec is None:
            report("unsupported_action", f"{path}/action", node.id, action=node.action, role=node.role)
            continue
        by_role[node.role].add(node.id)
        values: dict[str, JSONValue] = {}
        for port in node.inputs:
            location = field_path(f"{path}/inputs", port.name)
            expected = spec.inputs.get(port.name)
            site = ExpressionSite("input", port.name, port.expected_type)
            if expected is None:
                transfers = [reference_evidence(edge, location + "".join(f"/args/{i}" for i in use.arguments))
                             for (target, use), edges in bindings.items()
                             if target == node.id and use.kind == "input" and use.port == port.name
                             for edge in edges]
                report("extra_transfer" if transfers else "invalid_input", location, node.id, transfers=transfers)
            elif not port.present:
                report("missing_input", location, node.id, expected=expected)
            elif value := check_expression(port.expression, node.id, location, site, (expected,)):
                values[port.name] = value.known
        for port in node.outputs:
            if not port.present:
                continue
            location = field_path(f"{path}/outputs", port.name)
            expected = spec.outputs.get(port.name)
            if expected != port.declared_type:
                report("invalid_output", f"{location}/type", node.id, expected=expected, actual=port.declared_type)
                continue
            from_browser = expected == "page_view" or (node.action == "read" and node.role in ("table_row", "paragraph"))
            if from_browser != (port.expression is None):
                report("invalid_output", f"{location}/value", node.id, output_type=expected,
                       detail="Browser outputs omit the value expression; computed outputs require one")
            elif port.expression is not None:
                check_expression(port.expression, node.id, f"{location}/value",
                                 ExpressionSite("output", port.name, port.declared_type), (expected,))
        inputs[node.id] = values
        if "page" not in spec.inputs and ("label" not in spec.inputs or isinstance(values.get("label"), str)):
            location = f"{path}/inputs/label" if "label" in spec.inputs else f"{path}/role"
            try:
                bind_visible_target(node.role, values, first_screen)
            except ActionError as error:
                report(error.code, location, node.id, page_sequence=first_screen.sequence, detail=str(error))

    branches: dict[str, list[tuple[dict[str, str], bool]]] = defaultdict(list)
    after_indexes: dict[str, int] = defaultdict(int)
    for control in graph.controls:
        if control.kind == "after":
            index = after_indexes[control.target]
            fixed[control.target][control.source] = f"{positions[control.target]}/after/{index}"
            after_indexes[control.target] += 1
            continue
        path = f"{positions[control.target]}/cases/{control.case}"
        alternatives = branches[control.target]
        guard = check_expression(control.when, control.target, f"{path}/when",
                                 ExpressionSite("guard", None, "bool", control.case), ("bool",))
        if control.source == control.target and not control.repeat:
            report("invalid_order", f"{path}/from", control.target, detail="A self-loop must declare repeat")
        else:
            dependencies = guard_dependencies[control.target, control.case] | {control.source: f"{path}/from"}
            alternatives.append((dependencies, guard is None or guard.known is not False))

    def report_blocked(step_ids: set[str], entries: dict[str, list[dict[str, str]]], reached: set[str]) -> None:
        for step_id in step_ids:
            blockers = {source: path for entry in entries[step_id] for source, path in entry.items()
                        if source not in reached}
            location = min(blockers.values(), default=f"{positions[step_id]}/cases")
            report("invalid_order", location, step_id, waiting_for=sorted(blockers),
                   detail="No entry can start with the available prerequisites")

    # 静态结构须有入口。条件已知为假的可选路线只退出执行前提检查。
    declared_entries = {}
    entries = {}
    for step_id in steps:
        alternatives = [(fixed[step_id] | entry, enabled) for entry, enabled in branches.get(step_id, [({}, True)])]
        declared_entries[step_id] = [entry for entry, _ in alternatives]
        entries[step_id] = [entry for entry, enabled in alternatives if enabled]
    declared_reached = _reachable(declared_entries)
    report_blocked(steps.keys() - declared_reached, declared_entries, declared_reached)

    if task == LARGE_CHECKBOX_TASK:
        target_role = "target_checkbox"
        context = understand_task(first_screen)
        required = set(context.slots.get("targets", ()))
        if context.intent != "select_checkboxes":
            report("unrecognized_instruction", "", None, instruction=first_screen.instruction)
    elif task == TABLE_TASK:
        target_role = "table_answer_field"
        required = {control.label for control in first_screen.controls if control.role == target_role}
    elif task == SOFT_CHECKBOX_TASK:
        # 同义词的正确性由原生任务判定。验证只检查计划已声明的勾选与提交关系。
        target_role, required = "target_checkbox", set()
    else:
        target_role, required = "", set()

    if target_role:
        targets: dict[str, set[str]] = defaultdict(set)
        unknown_targets = set()
        for step_id in sorted(by_role[target_role]):
            label = inputs[step_id].get("label")
            if not isinstance(label, str):
                unknown_targets.add(step_id)
                continue
            targets[label].add(step_id)
            path = f"{positions[step_id]}/inputs"
            if task == LARGE_CHECKBOX_TASK:
                if context.intent == "select_checkboxes" and label not in required:
                    report("task_mismatch", f"{path}/label", step_id, actual=label, expected=sorted(required))
                continue
            if label not in required:
                continue
            for edge in bindings[step_id, ExpressionSite("input", "text", "text")]:
                source_label = inputs.get(edge.source, {}).get("label")
                if (edge.output_path == ("value",) and steps[edge.source].role == "table_row"
                        and isinstance(source_label, str) and source_label != label):
                    report("wrong_source", f"{path}/text/ref/0", step_id,
                           source_label=source_label, target_label=label,
                           source_label_path=f"{positions[edge.source]}/inputs/label",
                           **reference_evidence(edge, f"{path}/text"))
            if isinstance(value := inputs[step_id].get("text"), str):
                try:
                    row = bind_visible_target("table_row", {"label": label}, first_screen)
                except ActionError as error:
                    report(error.code, f"{path}/text", step_id, target_label=label, detail=str(error))
                else:
                    if isinstance(row.value, str) and value != row.value:
                        report("task_mismatch", f"{path}/text", step_id, target_label=label, actual=value,
                               expected=row.value, page_sequence=first_screen.sequence)

        submits = by_role["submit_button"]
        reached = _reachable(entries)
        if not submits:
            report("task_mismatch", "/steps", None, expected_role="submit_button")
        elif not submits & reached:
            report_blocked(submits & declared_reached, entries, reached)
        if not unknown_targets and (missing := sorted(required - targets.keys())):
            report("task_mismatch", "/steps", None, missing_targets=missing)
        ordered_targets = targets.keys() if task == SOFT_CHECKBOX_TASK else required & targets.keys()
        for label in sorted(ordered_targets):
            # 检查是否存在尚未完成该目标就能进入提交的路径。
            for step_id in sorted(submits & _reachable(entries, targets[label] | unknown_targets)):
                report("invalid_order", f"{positions[step_id]}/after", step_id, required_target=label)

    ordered = tuple(sorted(issues, key=lambda issue: (issue.path, issue.code, issue.step_id or "")))
    if any(issue.severity == "error" for issue in ordered):
        return ValidationResult("revise", ordered)
    return ValidationResult("accept_with_warning" if ordered else "accept", ordered)


def build_port_revision_messages(
    messages: tuple[Message, ...], raw: str, validation: ValidationResult,
) -> tuple[Message, ...]:
    """修订消息只包含来自原稿的定位和公开错误类别。"""
    feedback = {"decision": validation.decision, "issues": [
        {"code": issue.code, "severity": issue.severity, "path": issue.path, "step_id": issue.step_id}
        for issue in validation.issues
    ]}
    return (*messages, Message("assistant", raw),
            Message("user", REVISION_PROMPT + json.dumps(feedback, ensure_ascii=False)))
