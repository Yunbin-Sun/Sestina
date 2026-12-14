"""逐步代理只读取整案规划器的公开投影，每次在当前页面绑定一个原生动作。"""

from __future__ import annotations

import json
import time
from collections import deque
from dataclasses import asdict

from .kbs_actions import ACTION_FIELDS, public_actions
from .miniwob_env import (
    NATIVE_ACTION_PORTS,
    ActionError,
    EnvironmentError,
    catalog_screen,
)
from .miniwob_execute import bind_visible_target
from .native_task_catalog import action_ports
from .plan_dsl import _ObjectPairs, _unpack_json
from .provider import Message

MAX_STEPS = 30
INVALID_ACTION_RETRIES = 2
_NATIVE_VERBS = frozenset(verb for ports in NATIVE_ACTION_PORTS.values() for verb, _ in ports)
_SYSTEM = (
    'Act on the current public observation. Return one JSON object per turn.\n'
    'Action format: {"thought":"<immediate intent>","action":{"action":"<listed action>","role":"<listed role>","inputs":{}}}\n'
    'Finish format: {"thought":"<reason to stop>","action":{"action":"finish"}}\n'
    'Use the listed action and role together. Fill inputs with the required literal values. '
    'The current page is bound automatically: omit inputs of type page_view. '
    'Indexes and page numbers are one-based. ' + ACTION_FIELDS + '\n'
    'Before submitting or finishing, check the current observation to confirm that all requested conditions are met.'
)


def parse_react_reply(raw):
    """Read the reply envelope before binding the action to a page."""
    try:
        reply = _unpack_json(json.loads(raw, object_pairs_hook=_ObjectPairs))
    except (ValueError, TypeError, RecursionError):
        raise ActionError("malformed_response", "Expected a JSON object") from None
    if not isinstance(reply, dict):
        raise ActionError("malformed_response", "Expected a JSON object")
    thought = reply.pop("thought", None)
    if not isinstance(thought, str) or not thought.strip():
        raise ActionError("malformed_response", "Expected a nonempty thought")
    action = reply
    if isinstance(reply.get("action"), dict):
        if set(reply) != {"action"}:
            raise ActionError("malformed_response", "Unexpected fields outside the action object")
        action = reply["action"]
    if action == {"action": "finish"}:
        return thought, action
    if set(action) != {"action", "role", "inputs"}:
        raise ActionError("malformed_response", "Expected action, role and inputs")
    verb, role, inputs = action["action"], action["role"], action["inputs"]
    if not isinstance(verb, str) or verb not in _NATIVE_VERBS:
        raise ActionError("malformed_response", "Unknown action name")
    if not isinstance(role, str) or not role.strip() or not isinstance(inputs, dict):
        raise ActionError("malformed_response", "Invalid role or inputs")
    return thought, action


def _bind_action(raw, task, page):
    thought, action = parse_react_reply(raw)
    if action == {"action": "finish"}:
        return thought, action, None
    verb, role, inputs = action["action"], action["role"], action["inputs"]
    spec = NATIVE_ACTION_PORTS[task].get((verb, role))
    if spec is None:
        raise ActionError("unavailable_action", "This action and role are unavailable")
    required = {key: kind for key, kind in spec.inputs.items() if kind != "page_view"}
    if inputs.keys() != required.keys():
        raise ActionError("invalid_input", "Inputs must match the listed literal ports")
    for key, kind in required.items():
        value = inputs[key]
        valid = (kind == "text" and isinstance(value, str)
                 or kind == "positive_int" and type(value) is int and value > 0)
        if not valid:
            raise ActionError("invalid_input", f"{key} requires {kind}")
    return thought, action, bind_visible_target(role, inputs, page)


def _brief_observation(screen):
    # Each prior observation keeps scalar values and collection sizes. The model gets
    # all current labels and values in the same projection as the Free JSON planner.
    return {key: len(value) if isinstance(value, list) else value for key, value in screen.items()}


def run_react_slot(task, session, first_page, call, emit):
    """Run a reset slot. call(phase, messages) returns raw text and owns transport accounting."""
    started = time.monotonic()
    page = first_page
    history = deque(maxlen=4)
    ports = public_actions(action_ports(task))
    requests = steps = 0

    def finish(reason, terminal=None):
        return {
            "native_success": int(terminal is not None and terminal.complete_success),
            "native_terminal": asdict(terminal) if terminal is not None else None,
            "steps": steps, "online_requests": requests, "stop_reason": reason,
            "wall_seconds": time.monotonic() - started, "pse_applicable": False,
        }

    while steps < MAX_STEPS:
        turn = steps + 1
        public = catalog_screen(task, page)
        before = public["content"]
        for attempt in range(1, INVALID_ACTION_RETRIES + 2):
            terminal = session.terminal()
            if terminal is not None:
                return finish("native_terminal", terminal)
            messages = (
                Message("system", _SYSTEM),
                Message("user", json.dumps({"instruction": public["instruction"], "observation": before,
                                            "actions": ports, "history": list(history)},
                                           ensure_ascii=False, sort_keys=True)),
            )
            requests += 1
            phase = f"react_{turn:02d}" if attempt == 1 else f"react_{turn:02d}_retry{attempt - 1}"
            raw = call(phase, messages)
            terminal = session.terminal()
            if terminal is not None:
                return finish("native_terminal", terminal)
            try:
                thought, action, target = _bind_action(raw, task, page)
                if target is None:
                    emit("react_finish", turn=turn, thought=thought, action=action)
                    return finish("model_finish")
                transition = session.step(action["action"], target.ref, action["inputs"].get("text"))
            except ActionError as exc:
                emit("react_invalid_action", turn=turn, attempt=attempt, code=exc.code, detail=str(exc), raw=raw)
                if attempt > INVALID_ACTION_RETRIES:
                    return finish("invalid_action_limit")
                history.append({"invalid_action": raw[:256] if isinstance(raw, str) else None,
                                "feedback": exc.code})
                continue
            after_page, terminal = transition.page, transition.terminal
            if terminal is None and after_page is None:
                raise EnvironmentError("Nonterminal ReAct transition did not return a PageView")
            after = catalog_screen(task, after_page)["content"] if after_page is not None else None
            if transition.dispatched or terminal is None:
                steps += 1
            emit("react_step", turn=turn, attempt=attempt, thought=thought, action=action,
                 before=before, before_sequence=page.sequence, after=after,
                 after_sequence=after_page.sequence if after_page is not None else None,
                 dispatched=transition.dispatched, terminal=asdict(terminal) if terminal is not None else None)
            if terminal is not None:
                return finish("native_terminal", terminal)
            history.append({"observation": _brief_observation(before), "action": action})
            page = after_page
            break
    return finish("step_limit")
