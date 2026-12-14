"""按候选声明编码结构图，并为同构图生成稳定编号。"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import permutations
from typing import Literal, TypeAlias

from .plan_dsl import (
    ACTION_SPECS, DSL_VERSION, LEGACY_ACTION_SPECS, WORKFLOW_DSL_VERSION,
    CASE_SOURCE,
    CandidateError,
    CandidateIssue,
    CandidatePlan,
    Expression,
    Operation,
    OutputRef,
    Slot,
    SlotRef,
    field_path,
)

GRAPH_VERSION = "tgvp-graph-v2"
WORKFLOW_GRAPH_VERSION = "tgvp-graph-v3"
Condition: TypeAlias = tuple["Condition | str | int | bool", ...]
EdgeKind: TypeAlias = Literal["after", "branch", "binding"]
_LEGACY_ACTIONS = frozenset(action for action, _ in LEGACY_ACTION_SPECS)
_LEGACY_ROLES = frozenset(role for _, role in LEGACY_ACTION_SPECS)
_ACTIONS = frozenset(action for action, _ in ACTION_SPECS)
_ROLES = frozenset(role for _, role in ACTION_SPECS)


@dataclass(frozen=True, slots=True)
class GraphNode:
    id: str
    action: str
    role: str
    evidence: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GraphEdge:
    source: str
    target: str
    kind: EdgeKind
    evidence: tuple[str, ...]
    condition: Condition | None = None
    repeat: bool = False


@dataclass(frozen=True, slots=True)
class StructureGraph:
    nodes: tuple[GraphNode, ...]
    edges: tuple[GraphEdge, ...]
    version: str = GRAPH_VERSION


def graph_version_for_dsl(dsl_version: str) -> str:
    return WORKFLOW_GRAPH_VERSION if dsl_version == WORKFLOW_DSL_VERSION else GRAPH_VERSION


def _missing(code: str, path: str, message: str) -> CandidateError:
    return CandidateError(CandidateIssue("encode", code, message, path))


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _source(source: str | None, known_steps: set[str], path: str) -> str:
    if source is None:
        raise _missing("unspecified_source", path, "Upstream step is unspecified")
    if source not in known_steps:
        raise _missing("unknown_source", path, f"Upstream step {source!r} is not declared")
    return source


def _output_refs(expression: Expression, path: str) -> Iterator[tuple[OutputRef, str]]:
    if isinstance(expression, OutputRef):
        yield expression, f"{path}/ref"
    elif isinstance(expression, Operation):
        for index, argument in enumerate(expression.args):
            yield from _output_refs(argument, f"{path}/args/{index}")


def _condition_key(expr: Expression, path: str, source: str, slots: dict[str, Slot]) -> Condition:
    if isinstance(expr, SlotRef):
        slot = slots.get(expr.name)
        if slot is None:
            raise _missing("unknown_guard_slot", f"{path}/slot", "Branch slot has no declared role")
        return ("slot", slot.semantic_role)
    if isinstance(expr, OutputRef):
        if expr.source not in (CASE_SOURCE, source):
            raise _missing("invalid_guard_source", f"{path}/ref/0", "Branch conditions read from their declared source")
        return ("source", *expr.path)
    if not isinstance(expr, Operation):
        return ("literal", expr)

    args = tuple(
        _condition_key(argument, f"{path}/args/{index}", source, slots)
        for index, argument in enumerate(expr.args)
    )
    if expr.op in ("gt", "ge"):
        return ("lt" if expr.op == "gt" else "le", args[1], args[0])
    if expr.op == "eq":
        return ("eq", *sorted(args, key=_json_bytes))
    if expr.op == "and":
        terms: list[Condition] = []
        for argument in args:
            if argument[0] == "and":
                terms.extend(argument[1:])
            else:
                terms.append(argument)
        return ("and", *sorted(terms, key=_json_bytes))
    return (expr.op, *args)


def encode_graph(plan: CandidatePlan) -> StructureGraph:
    if not plan.steps:
        raise _missing("no_steps", "/steps", "No action steps were declared")

    actions, roles = (_LEGACY_ACTIONS, _LEGACY_ROLES) if plan.version == DSL_VERSION else (_ACTIONS, _ROLES)
    nodes = []
    known_steps: set[str] = set()
    for index, step in enumerate(plan.steps):
        path = f"/steps/{index}"
        if step.id in known_steps:
            raise _missing("duplicate_step_id", f"{path}/id", "Step ID identifies multiple steps")
        if step.action not in actions:
            raise _missing("unknown_action", f"{path}/action", "Action type has no registered label")
        if step.role not in roles:
            raise _missing("unknown_role", f"{path}/role", "Object role has no registered label")
        known_steps.add(step.id)
        nodes.append(GraphNode(step.id, step.action, step.role, (f"{path}/action", f"{path}/role")))

    edges = []
    for index, step in enumerate(plan.steps):
        path = f"/steps/{index}"
        for dependency_index, dependency in enumerate(step.after):
            evidence = f"{path}/after/{dependency_index}"
            source = _source(dependency, known_steps, evidence)
            edges.append(GraphEdge(source, step.id, "after", (evidence,)))

        bindings: dict[str, dict[str, None]] = {}

        def record_bindings(
            expr: Expression, expr_path: str, branches: tuple[tuple[str, str], ...]
        ) -> None:
            for ref, pointer in _output_refs(expr, expr_path):
                if ref.source != CASE_SOURCE:
                    source = _source(ref.source, known_steps, f"{pointer}/0")
                    bindings.setdefault(source, {})[pointer] = None
                    continue
                if not branches:
                    raise _missing(
                        "unspecified_source", f"{pointer}/0", "$from requires a declared branch source"
                    )
                for source, source_path in branches:
                    evidence = bindings.setdefault(source, {})
                    evidence[pointer] = None
                    evidence[source_path] = None

        case_sources = []
        for case_index, case in enumerate(step.cases):
            case_path = f"{path}/cases/{case_index}"
            source_path = f"{case_path}/from"
            source = _source(case.source, known_steps, source_path)
            case_sources.append((source, source_path))
            when_path = f"{case_path}/when"
            record_bindings(case.when, when_path, ((source, source_path),))
            condition = _condition_key(case.when, when_path, source, plan.slots)
            evidence_paths = (source_path, when_path)
            if case.repeat:
                evidence_paths += (f"{case_path}/repeat",)
            edges.append(GraphEdge(source, step.id, "branch", evidence_paths, condition, case.repeat))

        branches = tuple(case_sources)
        for name, expr in step.inputs.items():
            record_bindings(expr, field_path(f"{path}/inputs", name), branches)
        for name, output in step.outputs.items():
            if output.value is not None:
                output_path = field_path(f"{path}/outputs", name)
                record_bindings(output.value, f"{output_path}/value", branches)
        for source, evidence_by_pointer in bindings.items():
            edges.append(GraphEdge(source, step.id, "binding", tuple(evidence_by_pointer)))

    return StructureGraph(tuple(nodes), tuple(edges), graph_version_for_dsl(plan.version))


def _label_preserving_orders(groups: tuple[list[str], ...], index: int = 0) -> Iterator[tuple[str, ...]]:
    if index == len(groups):
        yield ()
        return
    for group_order in permutations(groups[index]):
        for following in _label_preserving_orders(groups, index + 1):
            yield group_order + following


def canonical_graph_bytes(graph: StructureGraph) -> bytes:
    groups: dict[tuple[str, str], list[str]] = {}
    for node in graph.nodes:
        groups.setdefault((node.action, node.role), []).append(node.id)
    labels = sorted(groups, key=_json_bytes)
    canonical_nodes = [label for label in labels for _ in groups[label]]

    # 固定节点标签顺序，只枚举同标签节点的映射。
    # 比较完整序列，保留边的方向、类型和重数。
    best = None
    for order in _label_preserving_orders(tuple(groups[label] for label in labels)):
        position = {node_id: index for index, node_id in enumerate(order)}
        edges = sorted(
            (
                (position[edge.source], position[edge.target], edge.kind, edge.repeat, edge.condition)
                for edge in graph.edges
            ),
            key=lambda edge: (edge[0], edge[1], _json_bytes(edge[2:])),
        )
        serialized = _json_bytes([canonical_nodes, edges])
        if best is None or serialized < best:
            best = serialized
    assert best is not None
    return best


def structure_class(graph: StructureGraph) -> str:
    return f"{graph.version}:{hashlib.sha256(canonical_graph_bytes(graph)).hexdigest()}"
