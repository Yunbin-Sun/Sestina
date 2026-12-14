"""从公开首屏和原稿转换可追溯的公共计划。"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, replace
from typing import Literal

from .miniwob_env import (
    NATIVE_ACTION_PORTS,
    SEARCH_TASK,
    SPINNER_TASK,
    MiniWoBSession,
    PageView,
    catalog_screen,
)
from .miniwob_execute import ActionEvent, ExecutionResult, ExecutionStop, execute_plan
from .native_task_catalog import planner_input
from .plan_dsl import (
    DSL_VERSION,
    WORKFLOW_DSL_VERSION,
    CandidateError,
    CandidateIssue,
    CandidatePlan,
    Expression,
    JSONValue,
    Output,
    OutputRef,
    Slot,
    SlotRef,
    Step,
    _ObjectPairs,
    _unpack_json,
    field_path,
    parse_candidate,
)
from .plan_structure import SourceLocation, SourceSpan
from .provider import Message

ADAPTATION_VERSION = "plan-adaptation-v1"
FreePlanFormat = Literal["free_json", "natural_language"]
PlanFormat = Literal["dsl", "free_json", "natural_language"]

_REQUEST = "Write a complete plan using only the public instruction, first screen, and available browser actions. "
_FORMAT_REQUIREMENT = {
    "free_json": "Return only valid JSON.",
    "natural_language": "Return only a natural-language plan.",
}
_VERBS = {
    "check": "check", "select": "check", "tick": "check", "read": "read",
    "fill": "input", "input": "input", "type": "input", "enter": "input", "put": "input",
    "click": "click", "press": "click", "submit": "click",
}
_KEYS = {
    "id": "id", "action": "action", "verb": "action", "op": "action", "operation": "action", "do": "action",
    "role": "role", "label": "label", "target": "label", "row": "label", "field": "label",
    "checkbox": "label", "targets": "label", "button": "label",
    "text": "text", "value": "text", "from": "from", "source": "from", "after": "after",
    "number": "number", "index": "index",
}
_ANNOTATIONS = {"title", "description", "note", "explanation"}
_ACTION_TARGETS = {
    "spinner up": "spinner_up", "up arrow": "spinner_up", "spinner down": "spinner_down",
    "down arrow": "spinner_down", "submit": "submit_button", "submit button": "submit_button",
    "search": "search_button", "search button": "search_button", "search box": "search_box",
    "next": "next_page", "next page": "next_page", "spinner": "spinner",
}
_NUMBERED_TARGET = re.compile(r"(page|result) (\d+)", re.IGNORECASE)
_NAME = r"[\w-]+"
_QUOTED = r'''"(?:\\.|[^"\\\n])*"|'[^'\n]*'|“[^”\n]*”|‘[^’\n]*’|\x60[^\x60\n]*\x60'''
_SEPARATOR = re.compile(
    rf"{_QUOTED}|(?P<then>(?:,\s*)?(?:\band\s+)?\bthen\b)"
    rf"|(?P<stop>[.;]|(?:,\s*)?\band\s+(?=\b(?:{'|'.join(_VERBS)})\b))",
    re.IGNORECASE,
)
_LIST_MARKER = re.compile(r"^\s*(?:(?P<id>\d+)[.)][ \t]+|[-*][ \t]+)?")
_CONTROL = r"checkbox(?:es)?|box(?:es)?|(?:table )?row|(?:answer |input )?field|input box|button"
_ARTICLE = r"(?:(?:the|a|an|that|this)\s+)?"
_GENERIC_TARGET = re.compile(rf"{_ARTICLE}(?:{_CONTROL})", re.IGNORECASE)
_SAME_FIELD = re.compile(rf"{_ARTICLE}(?:matching (?:answer |input )?field|"
                         r"(?:field|input box) (?:with|of) the same (?:label|name))", re.IGNORECASE)
_STEP_VALUE = re.compile(rf"(?:the )?value (?:read )?from step\s+(?P<id>{_NAME})", re.IGNORECASE)
_ROW_VALUE = re.compile(r"(?:the )?value (?:read )?(?:from|in) (?:the )?(?:table )?row\s+(.+)", re.IGNORECASE)
_READ_VALUE = re.compile(r"(?:(?:the )?(?:value (?:(?:you )?just )?read|read value)|(?:that|this|the) value|it)", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class VisibleTarget:
    role: str
    label: str


@dataclass(frozen=True, slots=True)
class PlanInterpretation:
    raw: str
    format: PlanFormat
    task: str
    candidate: CandidatePlan | None = None
    evidence: dict[str, SourceLocation] | None = None
    issue: CandidateIssue | None = None
    issue_evidence: SourceLocation | None = None
    alternatives: tuple[VisibleTarget, ...] = ()
    adapter_version: str = ADAPTATION_VERSION


@dataclass(frozen=True, slots=True)
class _Located:
    value: JSONValue
    location: SourceLocation


@dataclass(frozen=True, slots=True)
class _DraftAction:
    location: SourceLocation
    fields: dict[str, _Located]
    labels: tuple[_Located, ...] = ()
    after: tuple[_Located, ...] = ()
    then: SourceLocation | None = None
    outputs: _Located | None = None


class _InterpretationError(CandidateError):
    def __init__(self, code: str, message: str, location: SourceLocation,
                 alternatives: tuple[VisibleTarget, ...] = ()):
        super().__init__(CandidateIssue("interpret", code, message, location if isinstance(location, str) else None))
        self.location = location
        self.alternatives = alternatives


def build_free_plan_messages(task: str, first_page: PageView, *, format: FreePlanFormat) -> tuple[Message, ...]:
    """两种自由稿共享已登记的公开任务输入。"""
    public = planner_input(task, catalog_screen(task, first_page))
    return (
        Message("system", _REQUEST + _FORMAT_REQUIREMENT[format]),
        Message("user", json.dumps(public, ensure_ascii=False, sort_keys=True)),
    )


def _json_items(field: _Located) -> tuple[_Located, ...]:
    if isinstance(field.value, list):
        return tuple(_Located(value, field_path(field.location, index)) for index, value in enumerate(field.value))
    return (field,)


def _json_actions(raw: str, *, allow_output_declarations: bool) -> Iterator[_DraftAction]:
    try:
        document = _unpack_json(json.loads(raw, object_pairs_hook=_ObjectPairs))
    except json.JSONDecodeError as error:
        raise CandidateError(CandidateIssue(
            "parse", "invalid_json", error.msg, line=error.lineno, column=error.colno,
        )) from error
    path = ""
    if isinstance(document, dict):
        lists = [(key, value) for key, value in document.items() if key not in _ANNOTATIONS]
        if len(lists) != 1:
            raise _InterpretationError("unsupported_action_list", "Expected a single plan list", path)
        key, document = lists[0]
        path = field_path(path, key)
    if not isinstance(document, list):
        raise _InterpretationError("unsupported_action_list", "Expected an action list", path)

    for index, item in enumerate(document):
        location = field_path(path, index)
        if isinstance(item, str) and item.strip():
            yield from _text_actions(item, pointer=location)
            continue
        if not isinstance(item, dict):
            raise _InterpretationError("unsupported_action", "Expected an action object or phrase", location)
        fields = {}
        inputs = item.get("inputs", {})
        if not isinstance(inputs, dict):
            raise _InterpretationError("unsupported_inputs", "Expected an input object", location + "/inputs")
        outputs = (_Located(item["outputs"], field_path(location, "outputs"))
                   if allow_output_declarations and "outputs" in item else None)
        members = [(key, value, location) for key, value in item.items()
                   if key != "inputs" and (outputs is None or key != "outputs")]
        members.extend((key, value, location + "/inputs") for key, value in inputs.items())
        for key, value, parent in members:
            if key in _ANNOTATIONS:
                continue
            original = field_path(parent, key)
            name = _KEYS.get(key)
            if name is None:
                raise _InterpretationError("unsupported_field", f"Cannot interpret {key!r}", original)
            if name in fields:
                raise _InterpretationError("ambiguous_field", f"Multiple declarations of {name}", original)
            fields[name] = _Located(value, original)
        label = fields.get("label")
        after = fields.get("after")
        labels = _json_items(label) if label else ()
        if label and not labels:
            raise _InterpretationError("empty_target_list", "No target was stated in the list", label.location)
        if (label and isinstance(label.value, str) and item.get("target") == label.value
                and _GENERIC_TARGET.fullmatch(label.value)):
            fields["selector"] = label
            labels = ()
        yield _DraftAction(location, fields, labels, _json_items(after) if after else (), outputs=outputs)


def _outside_quotes(text: str, pattern: str) -> Iterator[re.Match[str]]:
    return (match for match in re.finditer(rf"{_QUOTED}|({pattern})", text, re.IGNORECASE) if match[1] is not None)


def _unquote(text: str) -> str:
    if not re.fullmatch(_QUOTED, text):
        return text
    if text.startswith('"'):
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
    return text[1:-1]


def _label(text: str) -> str | None:
    if re.fullmatch(_QUOTED, text):
        return _unquote(text)
    text = re.sub(rf"^{_ARTICLE}(?:(?:{_CONTROL})(?:\s+(?:labeled|labelled|named))?(?:\s+|$))?", "",
                  text, flags=re.IGNORECASE)
    text = re.sub(rf"\s+(?:{_CONTROL})$", "", text, flags=re.IGNORECASE).strip()
    return _unquote(text) if text else None


def _text_action(text: str, location: SourceLocation,
                 step_id: _Located | None, then: SourceLocation | None) -> _DraftAction:
    def at(lo: int, hi: int) -> SourceLocation:
        return location if isinstance(location, str) else SourceSpan(location.start + lo, location.start + hi)

    fields = {"id": step_id} if step_id is not None else {}
    after = ()
    start, end = 0, len(text)
    if marker := next(_outside_quotes(text, r"\b(?:if|unless|otherwise|until|before|repeat|do not|don't|or)\b"), None):
        raise _InterpretationError("unsupported_control", "Cannot convert this control expression",
                                   at(marker.start(), marker.end()))
    if order := next(_outside_quotes(text, r"\bafter\s+"), None):
        # 数字或名称必须来自原稿明确标出的步骤。
        order_end = text.find(",", order.end()) if order.start() == 0 else end
        references = text[order.end():order_end] if order_end != -1 else ""
        ids = re.fullmatch(rf"steps?\s+(?P<ids>{_NAME}(?:(?:\s*,\s*|\s+and\s+){_NAME})*)\s*", references, re.IGNORECASE)
        if ids is None:
            raise _InterpretationError("unsupported_order", "Expected named steps after 'after'",
                                       at(order.start(), end))
        base = order.end() + ids.start("ids")
        after = tuple(_Located(match[0], at(base + match.start(), base + match.end()))
                      for match in re.finditer(_NAME, ids["ids"]) if match[0].lower() != "and")
        if order.start() == 0:
            start = order_end + 1
        else:
            end = order.start()
    command = re.fullmatch(r"\s*(?P<verb>[a-z]+)\b(?:\s+(?P<body>.*?))?\s*", text[start:end], re.IGNORECASE)
    if command is None or command["verb"].lower() not in _VERBS:
        raise _InterpretationError("unsupported_action", "Cannot identify a supported action phrase", location)
    verb = command["verb"].lower()
    action = _VERBS[verb]
    fields["action"] = _Located(verb, at(start + command.start("verb"), start + command.end("verb")))
    body = command["body"] or ""
    base = start + command.start("body") if body else end

    def located(bounds: tuple[int, int]) -> _Located:
        lo, hi = bounds
        part = body[lo:hi]
        lo += len(part) - len(part.lstrip())
        hi = max(lo, hi - (len(part) - len(part.rstrip())))
        return _Located(part.strip(), at(base + lo, base + hi))

    target_ranges, value_range = [], None
    if action == "input":
        split = next(_outside_quotes(body, r"\b(?:with\s+(?!the same (?:label|name)\b)|into\s+)"), None)
        if split is None and verb != "fill":
            split = next(_outside_quotes(body, r"\b(?:in|to)\s+"), None)
        if split is not None:
            left, right = (0, split.start()), (split.end(), len(body))
            target, value_range = (left, right) if split[0].lower().startswith("with") else (right, left)
            target_ranges = [target]
        elif verb == "fill":
            target_ranges = [(0, len(body))]
        else:
            value_range = (0, len(body))
        if value_range is not None and (value := located(value_range)).value:
            phrase = value.value
            if match := _STEP_VALUE.fullmatch(phrase):
                fields["from"] = _Located(match["id"], value.location)
            elif match := _ROW_VALUE.fullmatch(phrase):
                fields["from_row"] = _Located(_label(match[1]), value.location)
            elif _READ_VALUE.fullmatch(phrase):
                fields["read_value"] = value
            elif re.fullmatch(_QUOTED, phrase) or not re.search(r"\b(?:value|result|contents?|matching)\b", phrase, re.IGNORECASE):
                fields["text"] = _Located(_unquote(phrase), value.location)
            else:
                raise _InterpretationError("unsupported_reference", "Cannot determine the stated value source",
                                           value.location)
    elif action == "check":
        begin = 0
        for split in _outside_quotes(body, r",\s*(?:and\s+)?|\s+\band\s+"):
            target_ranges.append((begin, split.start()))
            begin = split.end()
        target_ranges.append((begin, len(body)))
    elif verb != "submit" or body.lower() not in {"", "form", "the form"}:
        begin = 0
        if action == "read":
            begin = re.match(rf"(?:{_ARTICLE}value (?:from|in|of|for)\s+)?", body, re.IGNORECASE).end()
        target_ranges = [(begin, len(body))]
    labels = []
    for bounds in target_ranges:
        target = located(bounds)
        if action == "input" and _SAME_FIELD.fullmatch(target.value):
            fields["same_field"] = target
        elif next(_outside_quotes(target.value, r"\b(?:all|both|each|specified|listed|corresponding)\b"), None):
            raise _InterpretationError("unsupported_target", "This selector needs an explicit label", target.location)
        elif (label := _label(target.value)) is not None:
            labels.append(_Located(label, target.location))
        elif len(target_ranges) == 1:
            fields["selector"] = target
        else:
            raise _InterpretationError("unsupported_target", "Each listed target needs a label", target.location)
    return _DraftAction(location, fields, tuple(labels), after, then)


def _text_actions(text: str, *, pointer: str | None = None) -> Iterator[_DraftAction]:
    offset = 0
    then = None
    for line in text.splitlines(keepends=True):
        prefix = _LIST_MARKER.match(line)

        def locate(lo: int, hi: int, line_start: int = offset) -> SourceLocation:
            return pointer if pointer is not None else SourceSpan(line_start + lo, line_start + hi)

        step_id = _Located(prefix["id"], locate(*prefix.span("id"))) if prefix["id"] is not None else None
        lo = prefix.end()
        separators = [(match.start(), match.end(), match.lastgroup == "then")
                      for match in _SEPARATOR.finditer(line, lo) if match.lastgroup]
        for hi, end, connects in (*separators, (len(line), len(line), False)):
            fragment = line[lo:hi].strip()
            if fragment:
                start = lo + len(line[lo:hi]) - len(line[lo:hi].lstrip())
                yield _text_action(fragment, locate(start, start + len(fragment)), step_id, then)
                then, step_id = None, None
            if connects:
                then = locate(hi, end)
            lo = end
        offset += len(line)
    if then is not None:
        raise _InterpretationError("missing_action", "No following action was stated", then)


def _name(value: JSONValue) -> str | None:
    if type(value) is int:
        return str(value)
    return value if isinstance(value, str) and re.fullmatch(_NAME, value) else None


def _value_source(fields: dict[str, _Located], reads: dict[str, Expression],
                  previous_step: str | None) -> tuple[_Located | None, _Located | None, OutputRef | None]:
    literal = fields.get("text")
    source = fields.get("from")
    if literal and isinstance(literal.value, dict) and set(literal.value) == {"ref"}:
        location = field_path(literal.location, "ref")
        if source is not None:
            raise _InterpretationError("ambiguous_reference", "Two value sources were stated", location)
        source, literal = _Located(literal.value["ref"], location), None
    indirect = fields.get("read_value") or fields.get("from_row")
    if indirect is not None:
        possible = [step for step, label in reads.items() if "from_row" not in fields or label == indirect.value]
        if "read_value" in fields and "just" in indirect.value.lower() and previous_step in possible:
            possible = [previous_step]
        if len(possible) != 1:
            code = "ambiguous_reference" if possible else "unresolved_reference"
            raise _InterpretationError(code, "Cannot identify one preceding read for this value", indirect.location)
        source = _Located(possible[0], indirect.location)
    if source is None:
        return literal, None, None
    if literal is not None:
        raise _InterpretationError("ambiguous_reference", "Both a literal and a value source were stated", source.location)
    if step := _name(source.value):
        return None, source, OutputRef(step, ("value",))
    if isinstance(source.value, list) and len(source.value) >= 2:
        step, *path = source.value
        if (step := _name(step)) and all(isinstance(item, str) and item for item in path):
            return None, source, OutputRef(step, tuple(path))
    raise _InterpretationError("invalid_reference", "Expected a step ID or a step/output reference", source.location)


def _compile(actions: Iterable[_DraftAction], task: str, first_page: PageView,
             root: SourceLocation) -> tuple[CandidatePlan, dict[str, SourceLocation]]:
    steps: list[Step] = []
    slots: dict[str, Slot] = {}
    evidence: dict[str, SourceLocation] = {"": root, "/steps": root}
    groups: dict[str, tuple[str, ...]] = {}
    predecessors: list[tuple[tuple[str, SourceLocation], ...]] = []
    reads: dict[str, Expression] = {}
    page_step = None
    specs = NATIVE_ACTION_PORTS[task]
    for ordinal, draft in enumerate(actions, 1):
        fields = draft.fields
        verb = fields.get("action", _Located(None, draft.location))
        action = _VERBS.get(verb.value.lower()) if isinstance(verb.value, str) else None
        role_field = fields.get("role")
        labels = draft.labels
        numbered = {}
        if task in (SEARCH_TASK, SPINNER_TASK) and role_field is None:
            target = (labels[0] if len(labels) == 1 else fields.get("selector", verb))
            alias = target.value.casefold().removeprefix("the ") if isinstance(target.value, str) else ""
            if task == SEARCH_TASK and (match := _NUMBERED_TARGET.fullmatch(alias)):
                kind, value = match.groups()
                name, role = ("number", "page_number") if kind == "page" else ("index", "result_link")
                numbered[name] = _Located(int(value), target.location)
                role_field = _Located(role, target.location)
                labels = ()
            elif alias in _ACTION_TARGETS:
                role = "search_box" if alias == "search" and action == "input" else _ACTION_TARGETS[alias]
                role_field = _Located(role, target.location)
                labels = ()
        roles = [role for available, role in specs
                 if available == action and (role_field is None or role_field.value == role)]
        if len(roles) != 1:
            raise _InterpretationError("unsupported_action", "Cannot identify one supported action and role",
                                       role_field.location if role_field else verb.location)
        role, = roles
        spec = specs[action, role]
        declared_outputs = {}
        if declaration := draft.outputs:
            if not isinstance(declaration.value, dict):
                raise _InterpretationError("invalid_outputs", "Expected an output object", declaration.location)
            for name, value in declaration.value.items():
                pointer = field_path(declaration.location, name)
                kind = spec.outputs.get(name)
                if kind is None:
                    raise _InterpretationError("unsupported_output", f"Unknown output port {name!r}", pointer)
                if value == kind:
                    declared_outputs[name] = Output(kind, None)
                elif role == "table_row" and kind == "text" and isinstance(value, str):
                    declared_outputs[name] = Output(kind, value)
                else:
                    raise _InterpretationError("invalid_output_declaration",
                                               f"Expected a declaration for output type {kind!r}", pointer)
        declared_id = fields.get("id", _Located(str(ordinal), draft.location))
        group = _name(declared_id.value)
        if group is None:
            raise _InterpretationError("invalid_step_id", "Expected a step ID", declared_id.location)
        if group in groups:
            raise _InterpretationError("duplicate_step_id", f"Multiple steps are named {group!r}", declared_id.location)
        after = []
        for item in draft.after:
            name = _name(item.value)
            if name is None:
                raise _InterpretationError("invalid_order_reference", "Expected a predecessor step ID", item.location)
            after.append((name, item.location))
        if draft.then is not None:
            if not groups:
                raise _InterpretationError("unsupported_order", "'Then' requires a preceding action", draft.then)
            after.append((next(reversed(groups)), draft.then))

        literal, source, reference = _value_source(fields, reads, steps[-1].id if steps else None)
        if (supplied := literal or source) and "text" not in spec.inputs:
            raise _InterpretationError("unsupported_input", "This action has no text input", supplied.location)
        if same := fields.get("same_field"):
            matching = reads.get(reference.source) if reference is not None else None
            if not isinstance(matching, str):
                raise _InterpretationError("unresolved_target", "Cannot identify a label from the stated read",
                                           same.location)
            labels = (_Located(matching, same.location),)
        if len(labels) > 1 and action != "check":
            raise _InterpretationError("unsupported_target", "This action needs one target", draft.location)

        visible = [control for control in first_page.controls if control.role == role]
        selector = fields.get("selector", verb)
        for key in ("index", "number"):
            if key in fields:
                if key not in spec.inputs:
                    raise _InterpretationError("unsupported_input", f"This action has no {key} input", fields[key].location)
                numbered[key] = fields[key]
        ids = tuple(f"{group}.{index}" for index in range(1, len(labels) + 1)) if len(labels) > 1 else (group,)
        for step_id, label in zip(ids, labels or (None,)):
            candidates = [control for control in visible if label is None or control.label == label.value]
            if label is not None and role == "submit_button" and isinstance(label.value, str) and not candidates:
                candidates = [control for control in visible if control.label.casefold() == label.value.casefold()]
            location = label.location if label is not None else selector.location
            if len(candidates) > 1:
                alternatives = tuple(VisibleTarget(control.role, control.label) for control in candidates)
                raise _InterpretationError("ambiguous_target", "Multiple visible controls fit the target",
                                           location, alternatives)
            if "label" not in spec.inputs and label is not None and not candidates:
                raise _InterpretationError("unresolved_target", "No visible control fits the stated target", location)
            if "label" in spec.inputs and label is None and candidates:
                label = _Located(candidates[0].label, location)

            path = f"/steps/{len(steps)}"
            evidence.update({path: draft.location, path + "/action": verb.location, path + "/id": declared_id.location,
                             path + "/role": role_field.location if role_field else location})
            inputs: dict[str, Expression] = {}
            for name, field in (("label", label if "label" in spec.inputs else None), ("text", literal),
                                *numbered.items()):
                if field is None:
                    continue
                inp = field_path(path + "/inputs", name)
                evidence[inp] = field.location
                if isinstance(field.value, (str, int, bool)):
                    inputs[name] = field.value
                else:
                    # 保留显式缺值或错型，由公共执行器处理。
                    slot = f"{step_id}.{name}"
                    slots[slot] = Slot(name, spec.inputs[name], field.value)
                    evidence[field_path("/slots", slot)] = field.location
                    inputs[name] = SlotRef(slot)
            if reference is not None:
                inputs["text"] = reference
                ref_path = path + "/inputs/text/ref"
                evidence[ref_path] = source.location
                if isinstance(source.value, list):
                    evidence[ref_path + "/0"] = field_path(source.location, 0)

            if "page" in spec.inputs and page_step is not None:
                inputs["page"] = OutputRef(page_step, ("page",))
                evidence[path + "/inputs/page"] = location
            outputs = {name: Output(kind, None) for name, kind in spec.outputs.items() if kind == "page_view"
                       or role == "table_row"}
            outputs.update(declared_outputs)
            if "page" in outputs:
                page_step = step_id
            for name in outputs:
                evidence[field_path(path + "/outputs", name)] = verb.location
            if declaration is not None:
                for name, output in declared_outputs.items():
                    port = field_path(path + "/outputs", name)
                    source = field_path(declaration.location, name)
                    # 类型声明和读表字面值分别绑定到原稿字段。
                    evidence[port + ("/type" if output.value is None else "/value")] = source
            if action == "read" and "label" in inputs:
                reads[step_id] = inputs["label"]
            steps.append(Step(step_id, action, role, inputs, outputs, (), ()))
            predecessors.append(tuple(after))
        groups[group] = ids

    if not steps:
        raise _InterpretationError("no_steps", "No action was stated", root)
    for index, (step, references) in enumerate(zip(steps, predecessors)):
        edges = {}
        for name, location in references:
            for predecessor in groups.get(name, (name,)):
                edges.setdefault(predecessor, location)
        for order, location in enumerate(edges.values()):
            evidence[f"/steps/{index}/after/{order}"] = location
        steps[index] = replace(step, after=tuple(edges))
    return CandidatePlan(WORKFLOW_DSL_VERSION, slots, tuple(steps), ()), evidence


def interpret_plan(raw: str, *, format: PlanFormat, task: str, first_page: PageView,
                   dsl_version: str = DSL_VERSION, allow_output_declarations: bool = False) -> PlanInterpretation:
    """解析一份原稿，供结构编码和原生执行复用同一候选。"""
    try:
        if format == "dsl":
            return PlanInterpretation(raw, format, task, parse_candidate(raw, dsl_version))
        if format == "free_json":
            candidate, evidence = _compile(_json_actions(raw, allow_output_declarations=allow_output_declarations),
                                           task, first_page, "")
        elif format == "natural_language":
            candidate, evidence = _compile(_text_actions(raw), task, first_page, SourceSpan(0, len(raw)))
        else:
            raise ValueError(f"Unsupported plan format: {format}")
    except _InterpretationError as error:
        return PlanInterpretation(raw, format, task, issue=error.issue, issue_evidence=error.location,
                                  alternatives=error.alternatives)
    except CandidateError as error:
        return PlanInterpretation(raw, format, task, issue=error.issue, issue_evidence=error.issue.path)
    return PlanInterpretation(raw, format, task, candidate, evidence)


def execute_interpreted_plan(session: MiniWoBSession, interpretation: PlanInterpretation, *,
                             on_action: Callable[[ActionEvent], None] | None = None) -> ExecutionResult:
    """从已复位的会话执行候选，或记录原稿无法转换时的停点。"""
    if session.task != interpretation.task:
        raise ValueError("The plan and browser session must use the same task")
    if interpretation.candidate is None:
        page = session.observe()
        stop = ExecutionStop("interpretation_failed", None, interpretation.issue.code)
        return ExecutionResult(page, (), page, stop, session.terminal())
    return execute_plan(session, interpretation.candidate, action_specs=NATIVE_ACTION_PORTS[interpretation.task],
                        on_action=on_action)
