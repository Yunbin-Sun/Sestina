"""在 MiniWoB++ 公开页面上求值并执行计划。"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from .miniwob_env import (
    ActionError,
    ActionTransition,
    Control,
    EnvironmentError,
    MiniWoBSession,
    NativeTerminal,
    PageView,
    ReadTransition,
)
from .plan import ACTION_SPECS, CASE_SOURCE, PAGE_FIELDS, CandidatePlan
from .plan_dsl import (
    INTEGER_OPS,
    ActionSpec,
    Expression,
    JSONValue,
    Operation,
    OutputRef,
    SlotRef,
)

Value = JSONValue | PageView | tuple[Control, ...] | tuple[int, ...]


@dataclass(frozen=True, slots=True)
class ActionEvent:
    sequence: int
    step_id: str
    action: str
    role: str
    source_step: str | None
    source_event: int | None
    repeat: bool
    inputs: dict[str, JSONValue]
    target: Control
    dispatched: bool
    outputs: dict[str, JSONValue]
    before: PageView
    after: PageView | None
    observed_at_ms: int


@dataclass(frozen=True, slots=True)
class ExecutionStop:
    code: str
    step_id: str | None
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class ExecutionResult:
    initial: PageView
    events: tuple[ActionEvent, ...]
    last_page: PageView
    stop: ExecutionStop
    terminal: NativeTerminal | None


@dataclass(frozen=True, slots=True)
class _Arrival:
    step_id: str
    sequence: int
    source_sequence: int
    outputs: dict[str, Value]


class _Waiting(Exception):
    """表达式依赖的上游尚未执行。"""


def _typed(value: Value, kind: str, name: str) -> Value:
    if (
        (kind == "text" and isinstance(value, str))
        or (kind == "page_view" and isinstance(value, PageView))
        or (kind == "positive_int" and type(value) is int and value > 0)
        or (kind == "nonnegative_int" and type(value) is int and value >= 0)
        or (kind == "bool" and type(value) is bool)
        or (kind == "int" and type(value) is int)
    ):
        return value
    raise ActionError("invalid_value", f"{name} requires {kind}")


def _evidence(values: dict[str, Value]) -> dict[str, JSONValue]:
    return {
        name: {"page_sequence": value.sequence} if isinstance(value, PageView) else value
        for name, value in values.items()
    }


def bind_visible_target(role: str, inputs: dict[str, Value], current: PageView) -> Control:
    page = inputs.get("page", current)
    if page is not current:
        raise ActionError("stale_page", f"Declared page {page.sequence} is no longer current")
    matches = [control for control in page.controls if control.role == role]
    if role in ("target_checkbox", "table_row", "table_answer_field"):
        matches = [control for control in matches if control.label == inputs["label"]]
    elif role == "page_number":
        matches = [control for control in matches if int(control.label) == inputs["number"]]
    elif role in ("result_link", "folder_toggle"):
        index = inputs["index"]
        matches = matches[index - 1:index]
    elif role == "tree_item":
        # 原生任务按名字判定。同名节点均可完成，选可见顺序中的第一个。
        matches = [c for c in matches if c.label == inputs["label"]][:1]
    elif "label" in inputs:
        matches = [control for control in matches if control.label == inputs["label"]]
    if len(matches) != 1:
        code = "ambiguous_target" if matches else "missing_target"
        raise ActionError(code, f"Expected one visible {role}, found {len(matches)}")
    return matches[0]


def execute_plan(session: MiniWoBSession, plan: CandidatePlan, *,
                 action_specs: Mapping[tuple[str, str], ActionSpec] = ACTION_SPECS,
                 on_action: Callable[[ActionEvent], None] | None = None) -> ExecutionResult:
    initial = session.observe()
    events: list[ActionEvent] = []
    latest: dict[str, _Arrival] = {}
    known = {step.id for step in plan.steps}

    def evaluate(expr: Expression, source: _Arrival | None) -> Value:
        if isinstance(expr, SlotRef):
            slot = plan.slots.get(expr.name)
            if slot is None or slot.value is None:
                raise ActionError("missing_slot", f"No value for slot {expr.name!r}")
            return slot.value
        if isinstance(expr, OutputRef):
            if expr.source == CASE_SOURCE:
                arrival = source
                if arrival is None:
                    raise ActionError("invalid_reference", "$from requires a selected branch")
            else:
                if expr.source not in known:
                    raise ActionError("invalid_reference", f"Unknown output source {expr.source!r}")
                arrival = latest.get(expr.source)
                if arrival is None:
                    raise _Waiting(f"Waiting for output from {expr.source}")
            name, *fields = expr.path
            if name not in arrival.outputs:
                raise ActionError("invalid_reference", f"No output {arrival.step_id}.{name}")
            value = arrival.outputs[name]
            if not fields:
                return value
            if isinstance(value, PageView) and len(fields) == 1 and fields[0] in PAGE_FIELDS:
                return getattr(value, fields[0])
            raise ActionError("invalid_reference", f"No output field {'.'.join(expr.path)}")
        if isinstance(expr, Operation):
            if expr.op == "concat":
                return "".join(_typed(evaluate(arg, source), "text", "concat") for arg in expr.args)
            if expr.op == "not":
                return not _typed(evaluate(expr.args[0], source), "bool", "not")
            if expr.op == "contains":
                values, label = (evaluate(arg, source) for arg in expr.args)
                if not isinstance(values, (tuple, list)):
                    raise ActionError("invalid_value", "contains requires a list of labels")
                return _typed(label, "text", "contains") in values
            if expr.op == "and":
                return all(_typed(evaluate(arg, source), "bool", "and") for arg in expr.args)
            if expr.op == "count":
                collection = evaluate(expr.args[0], source)
                if not isinstance(collection, (tuple, list)):
                    raise ActionError("invalid_value", "count requires a list")
                return len(collection)
            left, right = (_typed(evaluate(arg, source), "int", expr.op) for arg in expr.args)
            if expr.op == "eq":
                return left == right
            if expr.op in {"ceil_div", "mod"} and right == 0:
                raise ActionError("invalid_value", f"{expr.op} divides by zero")
            return INTEGER_OPS[expr.op](left, right)
        return expr

    def finish(code: str, step_id: str | None, detail: str | None = None,
               terminal: NativeTerminal | None = None) -> ExecutionResult:
        return ExecutionResult(initial, tuple(events), session.observe(), ExecutionStop(code, step_id, detail), terminal)

    current_step = None
    try:
        while True:
            terminal = session.terminal()
            if terminal is not None:
                return finish("native_terminal", current_step, terminal=terminal)
            blocked = None
            for step in plan.steps:
                current_step = step.id
                previous = latest.get(step.id)
                source = None
                repeat = False
                if step.cases:
                    arrivals = (latest[case.source] for case in step.cases if case.source in latest)
                    source = max(arrivals, key=lambda arrival: arrival.sequence, default=None)
                    if source is None:
                        blocked = blocked or (step.id, "Waiting for a branch source")
                        continue
                if previous is not None:
                    if source is None or source.sequence <= previous.source_sequence:
                        continue
                if any(dependency not in latest for dependency in step.after):
                    blocked = blocked or (step.id, "Waiting for after dependencies")
                    continue
                try:
                    if source is not None:
                        cases = [case for case in step.cases if case.source == source.step_id
                                 and (previous is None or case.repeat)]
                        if not cases:
                            continue
                        selected = next((case for case in cases
                                         if _typed(evaluate(case.when, source), "bool", "when")), None)
                        if selected is None:
                            blocked = blocked or (step.id, "No condition matches the latest branch source")
                            continue
                        repeat = selected.repeat
                    operation = step.action, step.role
                    spec = action_specs.get(operation)
                    if spec is None or step.inputs.keys() != spec.inputs.keys():
                        raise ActionError("invalid_input", f"Inputs do not match action {step.action}/{step.role}")
                    table_read = operation == ("read", "table_row")
                    inputs = {name: _typed(evaluate(expr, source), spec.inputs[name], name)
                              for name, expr in step.inputs.items()}
                    outputs = {}
                    for name, output in step.outputs.items():
                        if spec.outputs.get(name) != output.type:
                            raise ActionError("invalid_output", f"Unsupported output declaration {name}")
                        if table_read and name == "value":
                            if output.value is not None:
                                raise ActionError("invalid_output", "Table output must come from the browser row")
                        elif output.type != "page_view" and not (step.role == "paragraph" and name == "word"):
                            if output.value is None:
                                raise ActionError("invalid_output", f"Output {name} needs an expression")
                            outputs[name] = _typed(evaluate(output.value, source), output.type, name)
                except _Waiting as error:
                    blocked = blocked or (step.id, str(error))
                    continue

                before = session.observe()
                target = bind_visible_target(step.role, inputs, before)
                if table_read:
                    transition = session.step("read", target.ref)
                    if isinstance(transition, ReadTransition) and transition.page is not None and "value" in step.outputs:
                        outputs["value"] = transition.value
                elif step.action == "read":
                    if step.role == "paragraph" and "word" in step.outputs:
                        words = target.label.split()
                        if inputs["index"] > len(words):
                            raise ActionError("invalid_value", "Word index exceeds the visible paragraph")
                        outputs["word"] = words[inputs["index"] - 1]
                    transition = ActionTransition(before, None, False, time.time_ns() // 1_000_000)
                else:
                    transition = session._act(step.action, target, inputs.get("text"))
                sequence = len(events) + 1
                if transition.page is not None:
                    if "page" in step.outputs:
                        outputs["page"] = transition.page
                    latest[step.id] = _Arrival(step.id, sequence, source.sequence if source else 0, outputs)
                if transition.dispatched or transition.terminal is None:
                    events.append(ActionEvent(
                        sequence, step.id, step.action, step.role, source.step_id if source else None,
                        source.sequence if source else None, repeat, _evidence(inputs), target,
                        transition.dispatched, _evidence(outputs), before, transition.page, transition.observed_at_ms,
                    ))
                    if on_action is not None:
                        on_action(events[-1])
                if transition.terminal is not None:
                    return finish("native_terminal", step.id, terminal=transition.terminal)
                if step.action == "check" and not any(
                    control.ref == target.ref and control.value is True for control in transition.page.controls
                ):
                    return finish("action_not_applied", step.id, "The checkbox remained unchecked")
                break
            else:
                if blocked:
                    return finish("no_executable_step", *blocked)
                return finish("plan_complete_without_terminal", events[-1].step_id if events else None)
    except ActionError as error:
        return finish(error.code, current_step, str(error))
    except EnvironmentError as error:
        return finish("environment_error", current_step, str(error))
