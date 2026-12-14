"""规划、验证和执行共用的版本化候选语法。"""

from __future__ import annotations

import json
import math
import operator
from dataclasses import dataclass
from typing import TypeAlias

DSL_VERSION = "tgvp-plan-v1"
WORKFLOW_DSL_VERSION = "tgvp-plan-v2"
CASE_SOURCE = "$from"
RESULT_RANK = "result_rank"
RESULT_RANK_ROLES = (RESULT_RANK, "global_rank", "rank")
JSONValue: TypeAlias = str | bool | int | float | None | list["JSONValue"] | dict[str, "JSONValue"]


@dataclass(frozen=True, slots=True)
class ActionSpec:
    inputs: dict[str, str]
    outputs: dict[str, str]


LEGACY_ACTION_SPECS = {
    ("check", "target_checkbox"): ActionSpec({"label": "text"}, {}),
    ("click", "submit_button"): ActionSpec({}, {}),
    ("input", "search_box"): ActionSpec({"text": "text"}, {}),
    ("click", "search_button"): ActionSpec({}, {"page": "page_view", "passed": "nonnegative_int"}),
    ("click", "result_link"): ActionSpec({"page": "page_view", "index": "positive_int"}, {}),
    ("click", "page_number"): ActionSpec({"page": "page_view", "number": "positive_int"}, {"page": "page_view"}),
    ("click", "next_page"): ActionSpec({"page": "page_view"}, {"page": "page_view", "passed": "nonnegative_int"}),
}
ACTION_SPECS = LEGACY_ACTION_SPECS | {
    ("input", "username_field"): ActionSpec({"text": "text"}, {}),
    ("input", "password_field"): ActionSpec({"text": "text"}, {}),
    ("input", "answer_field"): ActionSpec({"text": "text"}, {}),
    ("read", "paragraph"): ActionSpec({"index": "positive_int"}, {"word": "text"}),
    ("read", "spinner"): ActionSpec({}, {"page": "page_view"}),
    ("click", "spinner_up"): ActionSpec({}, {"page": "page_view"}),
    ("click", "spinner_down"): ActionSpec({}, {"page": "page_view"}),
    ("read", "tree"): ActionSpec({}, {"page": "page_view"}),
    ("click", "folder_toggle"): ActionSpec({"page": "page_view", "index": "positive_int"}, {"page": "page_view"}),
    ("click", "tree_item"): ActionSpec({"page": "page_view", "label": "text"}, {}),
}
LEGACY_PAGE_FIELDS = {"results": "result_list", "page_numbers": "page_number_list", "has_next": "bool"}
PAGE_FIELDS = LEGACY_PAGE_FIELDS | {"spinner_value": "int", "tree_labels": "text_list"}
INTEGER_OPS = {
    "add": operator.add, "sub": operator.sub, "mod": operator.mod,
    "ceil_div": lambda x, y: -(-x // y),
    "lt": operator.lt, "le": operator.le, "gt": operator.gt, "ge": operator.ge,
}


@dataclass(frozen=True, slots=True)
class Slot:
    role: str
    type: str
    value: JSONValue

    @property
    def semantic_role(self) -> str:
        """供首图编码和任务验证共用，role 保留候选中的原始拼写。"""
        return RESULT_RANK if self.role in RESULT_RANK_ROLES else self.role


@dataclass(frozen=True, slots=True)
class SlotRef:
    name: str


@dataclass(frozen=True, slots=True)
class OutputRef:
    source: str | None
    path: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Operation:
    op: str
    args: tuple[Expression, ...]


Expression: TypeAlias = str | int | bool | SlotRef | OutputRef | Operation


@dataclass(frozen=True, slots=True)
class Output:
    type: str
    value: Expression | None


@dataclass(frozen=True, slots=True)
class BranchCase:
    source: str | None
    when: Expression
    repeat: bool


@dataclass(frozen=True, slots=True)
class Step:
    id: str
    action: str
    role: str
    inputs: dict[str, Expression]
    outputs: dict[str, Output]
    after: tuple[str, ...]
    cases: tuple[BranchCase, ...]


@dataclass(frozen=True, slots=True)
class CandidatePlan:
    version: str
    slots: dict[str, Slot]
    steps: tuple[Step, ...]
    assumptions: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CandidateIssue:
    stage: str
    code: str
    message: str
    path: str | None = None
    line: int | None = None
    column: int | None = None


class CandidateError(ValueError):
    def __init__(self, issue: CandidateIssue):
        super().__init__(issue.message)
        self.issue = issue


def field_path(path: str, key: str | int) -> str:
    token = str(key).replace("~", "~0").replace("/", "~1")
    return f"{path}/{token}"


class _ObjectPairs(list):
    """先保留对象键值对，以便定位任意深度的重复成员。"""


def _unpack_json(value, path: str = "") -> JSONValue:
    if isinstance(value, _ObjectPairs):
        result = {}
        for name, child in value:
            child_path = field_path(path, name)
            if name in result:
                raise CandidateError(CandidateIssue("parse", "duplicate_key", "JSON member is repeated", child_path))
            result[name] = _unpack_json(child, child_path)
        return result
    if isinstance(value, list):
        return [_unpack_json(child, field_path(path, index)) for index, child in enumerate(value)]
    if isinstance(value, float) and not math.isfinite(value):
        raise CandidateError(CandidateIssue("parse", "invalid_number", "Expected a finite JSON number", path))
    return value


def _invalid(path: str, message: str) -> CandidateError:
    return CandidateError(CandidateIssue("parse", "invalid_dsl", message, path))


def _object(value: JSONValue, path: str, required: tuple[str, ...], optional: tuple[str, ...] = ()) -> dict[str, JSONValue]:
    if not isinstance(value, dict):
        raise _invalid(path, "Expected an object")
    for key in required:
        if key not in value:
            raise _invalid(field_path(path, key), "Required member is missing")
    for key in value:
        if key not in required and key not in optional:
            raise _invalid(field_path(path, key), "Unknown member")
    return value


def _mapping(value: JSONValue, path: str) -> dict[str, JSONValue]:
    if not isinstance(value, dict):
        raise _invalid(path, "Expected an object")
    for name in value:
        _name(name, field_path(path, name))
    return value


def _array(value: JSONValue, path: str) -> list[JSONValue]:
    if not isinstance(value, list):
        raise _invalid(path, "Expected an array")
    return value


def _name(value: JSONValue, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _invalid(path, "Expected a non-empty string")
    return value


_OP_ARITY = dict.fromkeys(INTEGER_OPS, 2) | {"count": 1}


def _expression(value: JSONValue, path: str, arity: dict[str, int]) -> Expression:
    if isinstance(value, (str, int, bool)):
        return value
    expression = _object(value, path, (), ("slot", "ref", "op", "args"))
    if expression.keys() == {"slot"}:
        return SlotRef(_name(expression["slot"], f"{path}/slot"))
    if expression.keys() == {"ref"}:
        parts = _array(expression["ref"], f"{path}/ref")
        if len(parts) < 2:
            raise _invalid(f"{path}/ref", "Expected a source and an output name")
        source = _name(parts[0], f"{path}/ref/0") if parts[0] is not None else None
        output_path = tuple(
            _name(part, f"{path}/ref/{index}") for index, part in enumerate(parts[1:], 1)
        )
        return OutputRef(source, output_path)
    if expression.keys() != {"op", "args"}:
        raise _invalid(path, "Expected a literal, slot reference, output reference or operator")

    op = _name(expression["op"], f"{path}/op")
    args = _array(expression["args"], f"{path}/args")
    if op == "and":
        if len(args) < 2:
            raise _invalid(f"{path}/args", "and requires at least two operands")
    elif op not in arity:
        raise _invalid(f"{path}/op", "Unknown operator")
    elif len(args) != arity[op]:
        raise _invalid(f"{path}/args", f"{op} requires {arity[op]} operands")
    return Operation(
        op, tuple(_expression(arg, f"{path}/args/{index}", arity) for index, arg in enumerate(args))
    )


def _step(value: JSONValue, path: str, arity: dict[str, int]) -> Step:
    step = _object(value, path, ("id", "action", "role"), ("inputs", "outputs", "after", "cases"))
    step_id = _name(step["id"], f"{path}/id")
    if step_id == CASE_SOURCE:
        raise _invalid(f"{path}/id", "$from is reserved for the current branch source")
    inputs = _mapping(step.get("inputs", {}), f"{path}/inputs")
    after = _array(step.get("after", []), f"{path}/after")
    outputs = {}
    for name, declaration in _mapping(step.get("outputs", {}), f"{path}/outputs").items():
        output_path = field_path(f"{path}/outputs", name)
        output = _object(declaration, output_path, ("type",), ("value",))
        outputs[name] = Output(
            _name(output["type"], f"{output_path}/type"),
            _expression(output["value"], f"{output_path}/value", arity) if "value" in output else None,
        )
    cases = []
    for index, declaration in enumerate(_array(step.get("cases", []), f"{path}/cases")):
        case_path = f"{path}/cases/{index}"
        case = _object(declaration, case_path, ("from", "when"), ("repeat",))
        source = _name(case["from"], f"{case_path}/from") if case["from"] is not None else None
        repeat = case.get("repeat", False)
        if not isinstance(repeat, bool):
            raise _invalid(f"{case_path}/repeat", "Expected a boolean")
        cases.append(BranchCase(source, _expression(case["when"], f"{case_path}/when", arity), repeat))
    return Step(
        step_id,
        _name(step["action"], f"{path}/action"),
        _name(step["role"], f"{path}/role"),
        {name: _expression(expr, field_path(f"{path}/inputs", name), arity) for name, expr in inputs.items()},
        outputs,
        tuple(_name(item, f"{path}/after/{index}") for index, item in enumerate(after)),
        tuple(cases),
    )


def parse_candidate(raw: str, dsl_version: str) -> CandidatePlan:
    if dsl_version not in (DSL_VERSION, WORKFLOW_DSL_VERSION):
        raise CandidateError(CandidateIssue(
            "parse", "unsupported_version", "Unsupported requested DSL version", "/version"
        ))
    try:
        document = _unpack_json(json.loads(raw, object_pairs_hook=_ObjectPairs))
    except json.JSONDecodeError as error:
        raise CandidateError(CandidateIssue(
            "parse", "invalid_json", error.msg, line=error.lineno, column=error.colno
        )) from error
    plan = _object(document, "", ("version", "slots", "steps"), ("assumptions",))
    if plan["version"] != dsl_version:
        raise CandidateError(CandidateIssue(
            "parse", "version_mismatch", "Candidate and requested DSL versions differ", "/version"
        ))
    slots = {}
    for name, declaration in _mapping(plan["slots"], "/slots").items():
        path = field_path("/slots", name)
        slot = _object(declaration, path, ("role", "type"), ("value",))
        slots[name] = Slot(
            _name(slot["role"], f"{path}/role"),
            _name(slot["type"], f"{path}/type"),
            slot.get("value"),
        )
    steps = _array(plan["steps"], "/steps")
    assumptions = _array(plan.get("assumptions", []), "/assumptions")
    arity = _OP_ARITY if dsl_version == DSL_VERSION else _OP_ARITY | {
        "contains": 2, "not": 1, "eq": 2, "concat": 2,
    }
    return CandidatePlan(
        dsl_version,
        slots,
        tuple(_step(step, f"/steps/{index}", arity) for index, step in enumerate(steps)),
        tuple(_name(item, f"/assumptions/{index}") for index, item in enumerate(assumptions)),
    )


# Historical MiniWoB projection excludes the later concat extension.
def parse_mini_archive(raw: str, dsl_version: str) -> CandidatePlan:
    if dsl_version not in (DSL_VERSION, WORKFLOW_DSL_VERSION):
        raise CandidateError(CandidateIssue(
            "parse", "unsupported_version", "Unsupported requested DSL version", "/version"
        ))
    try:
        document = _unpack_json(json.loads(raw, object_pairs_hook=_ObjectPairs))
    except json.JSONDecodeError as error:
        raise CandidateError(CandidateIssue(
            "parse", "invalid_json", error.msg, line=error.lineno, column=error.colno
        )) from error
    plan = _object(document, "", ("version", "slots", "steps"), ("assumptions",))
    if plan["version"] != dsl_version:
        raise CandidateError(CandidateIssue(
            "parse", "version_mismatch", "Candidate and requested DSL versions differ", "/version"
        ))
    slots = {}
    for name, declaration in _mapping(plan["slots"], "/slots").items():
        path = field_path("/slots", name)
        slot = _object(declaration, path, ("role", "type"), ("value",))
        slots[name] = Slot(
            _name(slot["role"], f"{path}/role"),
            _name(slot["type"], f"{path}/type"),
            slot.get("value"),
        )
    steps = _array(plan["steps"], "/steps")
    assumptions = _array(plan.get("assumptions", []), "/assumptions")
    arity = _OP_ARITY if dsl_version == DSL_VERSION else _OP_ARITY | {"contains": 2, "not": 1, "eq": 2}
    return CandidatePlan(
        dsl_version,
        slots,
        tuple(_step(step, f"/steps/{index}", arity) for index, step in enumerate(steps)),
        tuple(_name(item, f"/assumptions/{index}") for index, item in enumerate(assumptions)),
    )
