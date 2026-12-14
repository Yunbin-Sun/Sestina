"""四项实验使用的端口级计划结构与原文证据。"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from pathlib import Path
from typing import Literal

from .graph_canonical import Edge, canonical_bytes, json_key
from .plan_dsl import (
    ACTION_SPECS,
    CASE_SOURCE,
    DSL_VERSION,
    LEGACY_ACTION_SPECS,
    PAGE_FIELDS,
    WORKFLOW_DSL_VERSION,
    ActionSpec,
    CandidateError,
    CandidateIssue,
    CandidatePlan,
    Expression,
    JSONValue,
    Operation,
    OutputRef,
    Slot,
    SlotRef,
    field_path,
    parse_candidate,
)

PORT_GRAPH_VERSION = "tgvp-graph-v4"
ActionSpecs = Mapping[tuple[str, str], ActionSpec]


@dataclass(frozen=True, slots=True)
class SourceSpan:
    """原文中从零起算的半开字符区间。"""

    start: int
    end: int


SourceLocation = str | SourceSpan  # 字符串是原文 JSON Pointer。


@dataclass(frozen=True, slots=True)
class PlanPort:
    """区分公共端口规格与原稿实际声明，缺失端口保留所属步骤的证据。"""

    name: str
    expected_type: str | None
    declared_type: str | None
    present: bool
    expression: Expression | None
    evidence: tuple[SourceLocation, ...]


@dataclass(frozen=True, slots=True)
class ActionNode:
    id: str
    action: str
    role: str
    inputs: tuple[PlanPort, ...]
    outputs: tuple[PlanPort, ...]
    evidence: tuple[SourceLocation, ...]


@dataclass(frozen=True, slots=True)
class ControlDependency:
    source: str
    target: str
    kind: Literal["after", "branch"]
    evidence: tuple[SourceLocation, ...]
    case: int | None = None
    priority: int = 0
    when: Expression | None = None
    repeat: bool = False


@dataclass(frozen=True, slots=True)
class ExpressionSite:
    """case 表示条件所属分支，arguments 是原稿的操作数索引。"""

    kind: Literal["input", "output", "guard"]
    port: str | None
    port_type: str | None
    case: int | None = None
    arguments: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class DataBinding:
    """via_case 指向解析 `$from` 所依据的分支。"""

    source: str
    output_path: tuple[str, ...]
    source_type: str | None
    output_declared: bool
    target: str
    site: ExpressionSite
    via_case: int | None
    evidence: tuple[SourceLocation, ...]


@dataclass(frozen=True, slots=True)
class SlotBinding:
    name: str
    target: str
    site: ExpressionSite
    declared: bool
    evidence: tuple[SourceLocation, ...]


@dataclass(frozen=True, slots=True)
class PlanStructure:
    nodes: tuple[ActionNode, ...]
    controls: tuple[ControlDependency, ...]
    bindings: tuple[DataBinding, ...]
    slot_bindings: tuple[SlotBinding, ...]
    slots: dict[str, Slot]


@dataclass(frozen=True, slots=True)
class EncodedStructure:
    raw: str
    dsl_version: str
    graph_version: str = PORT_GRAPH_VERSION
    graph: PlanStructure | None = None
    structure_class: str | None = None
    value_structure_class: str | None = None
    issue: CandidateIssue | None = None
    issue_evidence: SourceLocation | None = None


def _error(code: str, path: str, message: str) -> CandidateError:
    return CandidateError(CandidateIssue("encode", code, message, path))


def _location(path: str, evidence: Mapping[str, SourceLocation] | None) -> SourceLocation | None:
    if evidence is None:
        return path
    while path and path not in evidence:
        path = path.rsplit("/", 1)[0]
    return evidence.get(path)


def _build_graph(
    plan: CandidatePlan, action_specs: ActionSpecs, evidence: Mapping[str, SourceLocation] | None,
) -> PlanStructure:
    def proof(*paths: str) -> tuple[SourceLocation, ...]:
        locations = tuple(dict.fromkeys(
            location for path in paths if (location := _location(path, evidence)) is not None
        ))
        if not locations:
            raise _error("missing_evidence", paths[0], "No original evidence for this graph element")
        return locations

    if not plan.steps:
        raise _error("no_steps", "/steps", "No action steps were declared")

    actions = {action for action, _ in action_specs}
    roles = {role for _, role in action_specs}
    nodes = []
    paths: dict[str, str] = {}
    empty_spec = ActionSpec({}, {})
    for index, step in enumerate(plan.steps):
        path = f"/steps/{index}"
        if step.id in paths:
            raise _error("duplicate_step_id", f"{path}/id", "Step ID identifies multiple steps")
        if step.action not in actions:
            raise _error("unknown_action", f"{path}/action", "Action type has no registered label")
        if step.role not in roles:
            raise _error("unknown_role", f"{path}/role", "Target role has no registered label")
        paths[step.id] = path
        spec = action_specs.get((step.action, step.role), empty_spec)
        inputs = tuple(
            PlanPort(name, spec.inputs.get(name), None, name in step.inputs, step.inputs.get(name),
                     proof(field_path(f"{path}/inputs", name) if name in step.inputs else path))
            for name in sorted(spec.inputs.keys() | step.inputs.keys())
        )
        outputs = []
        for name in sorted(spec.outputs.keys() | step.outputs.keys()):
            output = step.outputs.get(name)
            output_path = field_path(f"{path}/outputs", name)
            pointers = [f"{output_path}/type"] if output else [path]
            if output is not None and output.value is not None:
                pointers.append(f"{output_path}/value")
            outputs.append(PlanPort(
                name, spec.outputs.get(name), output.type if output else None, output is not None,
                output.value if output else None, proof(*pointers),
            ))
        nodes.append(ActionNode(step.id, step.action, step.role, inputs, tuple(outputs),
                                proof(f"{path}/action", f"{path}/role")))

    def source_id(source: str | None, path: str) -> str:
        if source is None:
            raise _error("unspecified_source", path, "Upstream step is unspecified")
        if source not in paths:
            raise _error("unknown_source", path, f"Upstream step {source!r} is not declared")
        return source

    output_ports = {node.id: {port.name: port for port in node.outputs} for node in nodes}
    controls: list[ControlDependency] = []
    bindings: list[DataBinding] = []
    slots: list[SlotBinding] = []

    def visit(expr: Expression, target: str, site: ExpressionSite, pointer: str, branches: list[str]) -> None:
        if isinstance(expr, SlotRef):
            declared = expr.name in plan.slots
            slot_path = field_path("/slots", expr.name)
            pointers = [f"{pointer}/slot"]
            if declared:
                pointers.extend((f"{slot_path}/role", f"{slot_path}/type"))
                if plan.slots[expr.name].value is not None:
                    pointers.append(f"{slot_path}/value")
            slots.append(SlotBinding(expr.name, target, site, declared, proof(*pointers)))
        elif isinstance(expr, OutputRef):
            reference_path = f"{pointer}/ref"
            source_path = f"{reference_path}/0"
            if expr.source == CASE_SOURCE:
                if not branches:
                    raise _error("unspecified_source", source_path, "$from requires a declared branch source")
                cases = range(len(branches)) if site.case is None else (site.case,)
                sources = [(branches[case], case) for case in cases]
            else:
                sources = [(source_id(expr.source, source_path), None)]
            name, *fields = expr.path
            for source, case in sources:
                output = output_ports[source].get(name)
                kind = output.declared_type if output else None
                if fields:
                    kind = PAGE_FIELDS.get(fields[0]) if kind == "page_view" and len(fields) == 1 else None
                pointers = [reference_path]
                if case is not None:
                    pointers.append(f"{paths[target]}/cases/{case}/from")
                source_evidence = output.evidence if output else proof(paths[source])
                bindings.append(DataBinding(
                    source, expr.path, kind, output is not None and output.present, target, site, case,
                    tuple(dict.fromkeys((*proof(*pointers), *source_evidence))),
                ))
        elif isinstance(expr, Operation):
            for index, argument in enumerate(expr.args):
                visit(argument, target, replace(site, arguments=(*site.arguments, index)),
                      f"{pointer}/args/{index}", branches)

    for step, node in zip(plan.steps, nodes):
        path = paths[node.id]
        for index, dependency in enumerate(step.after):
            pointer = f"{path}/after/{index}"
            controls.append(ControlDependency(source_id(dependency, pointer), node.id, "after", proof(pointer)))

        branches: list[str] = []
        priorities: Counter[str] = Counter()
        for index, case in enumerate(step.cases):
            case_path = f"{path}/cases/{index}"
            source = source_id(case.source, f"{case_path}/from")
            branches.append(source)
            pointers = [f"{case_path}/from", f"{case_path}/when"]
            if case.repeat:
                pointers.append(f"{case_path}/repeat")
            controls.append(ControlDependency(source, node.id, "branch", proof(*pointers), index,
                                              priorities[source], case.when, case.repeat))
            priorities[source] += 1

        for index, case in enumerate(step.cases):
            visit(case.when, node.id, ExpressionSite("guard", None, "bool", index),
                  f"{path}/cases/{index}/when", branches)
        for port in node.inputs:
            if port.expression is not None:
                visit(port.expression, node.id, ExpressionSite("input", port.name, port.expected_type),
                      field_path(f"{path}/inputs", port.name), branches)
        for port in node.outputs:
            if port.expression is not None:
                visit(port.expression, node.id, ExpressionSite("output", port.name, port.declared_type),
                      f"{field_path(f'{path}/outputs', port.name)}/value", branches)

    return PlanStructure(tuple(nodes), tuple(controls), tuple(bindings), tuple(slots), plan.slots)


def _signature(graph: PlanStructure, *, with_values: bool) -> str:
    # 无引用的表达式内联为标签，独立同类动作可作为真正可互换的顶点处理。
    labels: list[tuple] = [() for _ in graph.nodes]
    edges: list[Edge] = []
    step_ids = {node.id: index for index, node in enumerate(graph.nodes)}
    branch_ids = {}
    for control in graph.controls:
        source, target = step_ids[control.source], step_ids[control.target]
        if control.kind == "after":
            edges.append((source, target, ("after",)))
        else:
            branch = len(labels)
            branch_ids[control.target, control.case] = branch
            labels.append(("branch", control.repeat, control.priority))
            edges.extend(((source, branch, ("from",)), (branch, target, ("branch",))))

    def parameter(kind: str, value: JSONValue) -> tuple:
        if with_values:
            return ("parameter", kind, ("unset",) if value is None else ("value", value))
        return ("parameter", kind)

    slot_uses = Counter(binding.name for binding in graph.slot_bindings)
    slot_terms = {name: parameter(graph.slots[name].type, graph.slots[name].value)
                  if name in graph.slots else ("missing_slot",) for name in slot_uses}
    shared_slots = {}
    for name, count in slot_uses.items():
        if count > 1:
            shared_slots[name] = len(labels)
            labels.append(("shared_slot", slot_terms[name]))

    bindings: dict[tuple[str, ExpressionSite], list[DataBinding]] = defaultdict(list)
    for binding in graph.bindings:
        bindings[binding.target, binding.site].append(binding)

    def and_terms(expr: Expression, path: tuple[int, ...]):
        if isinstance(expr, Operation) and expr.op == "and":
            for index, item in enumerate(expr.args):
                yield from and_terms(item, (*path, index))
        else:
            yield path, expr

    def expression(expr: Expression | None, step: str, site: ExpressionSite) -> tuple[tuple, int | None]:
        if expr is None:
            return ("empty",), None
        if isinstance(expr, SlotRef):
            if expr.name in shared_slots:
                return ("linked",), shared_slots[expr.name]
            return slot_terms[expr.name], None
        if isinstance(expr, OutputRef):
            references = bindings[step, site]
            reference = len(labels)
            labels.append(("reference",))
            if len({item.source for item in references}) == 1:
                item = references[0]
                edges.append((step_ids[item.source], reference,
                              ("output", item.output_path, item.source_type, item.output_declared)))
            else:
                for item in references:
                    edges.append((branch_ids[step, item.via_case], reference,
                                  ("case_output", item.output_path, item.source_type, item.output_declared)))
            return ("linked",), reference
        if isinstance(expr, Operation):
            operator = expr.op
            arguments = [((*site.arguments, index), item) for index, item in enumerate(expr.args)]
            if operator == "and":
                arguments = list(and_terms(expr, site.arguments))
            elif operator in ("gt", "ge"):
                operator = {"gt": "lt", "ge": "le"}[operator]
                arguments.reverse()
            inlined = []
            linked = []
            for ordinal, (path, argument) in enumerate(arguments):
                position = None if operator in ("eq", "and") else ordinal
                term, vertex = expression(argument, step, replace(site, arguments=path))
                if vertex is None:
                    inlined.append((position, term))
                else:
                    linked.append((vertex, ("argument", position)))
            label = ("operator", operator, tuple(sorted(inlined, key=json_key)))
            if not linked:
                return label, None
            vertex = len(labels)
            labels.append(label)
            edges.extend((child, vertex, arc) for child, arc in linked)
            return ("linked",), vertex
        if isinstance(expr, bool) and site.kind == "guard" and not site.arguments:
            return ("branch_switch", expr), None
        explicit_type = site.port_type if not site.arguments else None
        kind = explicit_type or {str: "text", int: "int", bool: "bool"}[type(expr)]
        return parameter(kind, expr), None

    for node in graph.nodes:
        owner = step_ids[node.id]
        ports = []
        for direction, items in (("input", node.inputs), ("output", node.outputs)):
            for port in items:
                port_type = port.expected_type if direction == "input" else port.declared_type
                term, child = expression(port.expression, node.id, ExpressionSite(direction, port.name, port_type))
                ports.append((direction, port.name, port.expected_type, port.declared_type, port.present, term))
                if child is not None:
                    edges.append((child, owner, (direction, port.name)))
        labels[owner] = ("action", node.action, node.role, tuple(ports))

    for control in graph.controls:
        if control.kind == "branch":
            owner = branch_ids[control.target, control.case]
            term, child = expression(control.when, control.target, ExpressionSite("guard", None, "bool", control.case))
            labels[owner] += (term,)
            if child is not None:
                edges.append((child, owner, ("guard",)))

    mode = b"values\n" if with_values else b"structure\n"
    return f"{PORT_GRAPH_VERSION}:{sha256(mode + canonical_bytes(labels, edges)).hexdigest()}"


def encode_structure(
    plan: CandidatePlan, *, raw: str, action_specs: ActionSpecs,
    evidence: Mapping[str, SourceLocation] | None = None,
) -> EncodedStructure:
    """编码已解析计划。适配器以公共计划的字段路径映射到原文位置。"""
    try:
        graph = _build_graph(plan, action_specs, evidence)
    except CandidateError as error:
        path = error.issue.path
        return EncodedStructure(raw, plan.version, issue=error.issue,
                                issue_evidence=_location(path, evidence) if path is not None else None)
    return EncodedStructure(raw, plan.version, graph=graph, structure_class=_signature(graph, with_values=False),
                            value_structure_class=_signature(graph, with_values=True))


def encode_structure_candidate(
    raw: str, *, dsl_version: str, action_specs: ActionSpecs | None = None,
) -> EncodedStructure:
    """解析 DSL 原文并生成两种端口级签名。"""
    try:
        plan = parse_candidate(raw, dsl_version)
    except CandidateError as error:
        return EncodedStructure(raw, dsl_version, issue=error.issue, issue_evidence=error.issue.path)
    if action_specs is None:
        action_specs = LEGACY_ACTION_SPECS if dsl_version == DSL_VERSION else ACTION_SPECS
    return encode_structure(plan, raw=raw, action_specs=action_specs)


def main() -> None:
    from .miniwob_env import NATIVE_ACTION_PORTS

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph-version", choices=(PORT_GRAPH_VERSION,), required=True)
    parser.add_argument("--dsl-version", choices=(DSL_VERSION, WORKFLOW_DSL_VERSION), default=DSL_VERSION)
    parser.add_argument("--task", choices=tuple(NATIVE_ACTION_PORTS))
    parser.add_argument("paths", metavar="CANDIDATE.json", type=Path, nargs="+")
    args = parser.parse_args()

    specs = NATIVE_ACTION_PORTS.get(args.task)
    results = []
    for path in args.paths:
        try:
            raw = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeError) as error:
            parser.error(f"{path}: {error}")
        result = encode_structure_candidate(raw, dsl_version=args.dsl_version, action_specs=specs)
        results.append({"file": str(path), **asdict(result)})
    json.dump(results, sys.stdout, indent=2, allow_nan=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
