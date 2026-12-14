"""Whole-plan arms for the independent KBS MiniWoB++ panel."""

from __future__ import annotations

import json
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from .kbs_actions import ACTION_FIELDS, public_actions
from .miniwob_env import NATIVE_ACTION_PORTS, EnvironmentError, catalog_screen
from .plan_adaptation import (
    build_free_plan_messages,
    interpret_plan,
)
from .plan_dsl import WORKFLOW_DSL_VERSION, _ObjectPairs, _unpack_json
from .plan_structure import EncodedStructure, encode_structure
from .port_validation import (
    PORT_VALIDATOR_VERSION,
    build_port_revision_messages,
    validate_port_plan,
)
from .provider import Message
from .template_retrieval import (
    FULL,
    REMOVE_TEMPLATE,
    MiniLMSemantic,
    build_generation_input,
    load_library,
    load_settings,
    prepare_template_route,
)

# Verbalizations of the applicability conditions, bound inputs and recipe in
# the M-A frozen materials/library.json. Every memory arm sees the same tuple.
WORKFLOW_MEMORIES = (
    (
        "checkbox-select-and-submit",
        (
            "With one Submit button and a unique visible checkbox matching each requested label exactly, "
            "check each named checkbox. Click Submit after all requested boxes are checked."
        ),
    ),
    (
        "paragraph-word-and-submit",
        (
            "With one visible paragraph, one answer field and one Submit button, "
            "read the word at the requested one-based position, enter that word in the answer field, then click Submit."
        ),
    ),
    (
        "adjust-spinner-and-submit",
        (
            "With a numeric field and two unit-step arrows, read the current value. "
            "Click up if below the requested number or down if above it. Check the value after each click. "
            "Click Submit when the value equals the requested number."
        ),
    ),
)

FREE_ARMS = {
    "free_json": (False, False),
    "b1_memory": (True, False),
    "b2_refine": (False, True),
    "b12_memory_refine": (True, True),
}
_REFINE_PROMPT = (
    "Check the first-draft Free JSON plan against the task instruction and public first screen before execution. "
    "Return a JSON object with a brief text diagnosis and a boolean needs_revision. "
    "If the plan is correct, set needs_revision to false and omit revised_plan. "
    "If it needs correction, set needs_revision to true and include the complete replacement Free JSON plan "
    "as the JSON value of revised_plan."
)


def load_routing(model_dir: Path, materials_dir: Path):
    library = load_library(materials_dir / "workflow-library-v2.json")
    settings = load_settings(materials_dir / "retrieval.json", library)
    return library, settings, MiniLMSemantic(model_dir, library)


def compute_route(task, first, routing, expected):
    """Route the live first screen and cross-check the frozen routing label."""
    route = prepare_template_route(task, first, *routing)
    audit = _route_details(route)
    if any(
        audit[key] != expected[key]
        for key in ("assignment", "selected_template_id", "fallback_code")
    ):
        raise EnvironmentError(
            f"Live template route differs from the frozen panel: {audit}"
        )
    return route


def _route_details(route):
    return {
        "assignment": "fallback" if route.program_raw is None else "hit",
        "selected_template_id": route.selected.template.id if route.selected else None,
        "fallback_code": route.fallback.code if route.fallback else None,
        "candidate_scores": {
            entry.template_id: str(entry.total) for entry in route.scores.candidates
        },
    }


def _free_messages(task, first, with_memory):
    system, public = build_free_plan_messages(task, first, format="free_json")
    body = json.loads(public.content)
    body["actions"] = public_actions(body["actions"])
    public = Message("user", json.dumps(body, ensure_ascii=False, sort_keys=True))
    system = Message("system", system.content + " " + ACTION_FIELDS)
    if with_memory:
        memories = "\n".join(f"- {memory}" for _, memory in WORKFLOW_MEMORIES)
        system = Message("system", system.content + "\nWorkflow memories:\n" + memories)
    return system, public


def _refine_messages(task, first, draft):
    screen = catalog_screen(task, first)
    public = {
        "instruction": first.instruction,
        "first_screen": screen["content"],
        "first_draft": draft,
    }
    return Message("system", _REFINE_PROMPT), Message(
        "user", json.dumps(public, ensure_ascii=False, sort_keys=True)
    )


def _refine(task, first, draft, call, emit):
    final = draft
    fields = {"raw": None, "needs_revision": None, "diagnosis": None}
    try:
        reply = call("self_refine", _refine_messages(task, first, draft))
    except RequestFailed as error:
        if error.status not in ("protocol_error", "empty_output"):
            raise
        emit(
            "self_refine_decision",
            **fields,
            status="parse_failed",
            error=str(error),
            response_status=error.status,
        )
        return draft
    fields["raw"] = reply
    try:
        decision = _unpack_json(json.loads(reply, object_pairs_hook=_ObjectPairs))
        if (
            not isinstance(decision, dict)
            or type(decision.get("needs_revision")) is not bool
        ):
            raise ValueError("Expected a boolean needs_revision")
        fields["needs_revision"] = decision["needs_revision"]
        diagnosis = decision.get("diagnosis")
        if not isinstance(diagnosis, str) or not diagnosis.strip():
            raise ValueError("Expected a nonempty text diagnosis")
        fields["diagnosis"] = diagnosis
        if decision["needs_revision"]:
            revised = decision.get("revised_plan")
            if not isinstance(revised, (dict, list)):
                raise ValueError(
                    "Expected a complete Free JSON object or array in revised_plan"
                )
            raw = json.dumps(revised, ensure_ascii=False, allow_nan=False)
            parsed = interpret_plan(
                raw, format="free_json", task=task, first_page=first
            )
            if parsed.issue is not None:
                raise ValueError(f"Unparseable revised_plan: {parsed.issue.code}")
            final = raw
            fields["status"] = "adopted_revision"
        else:
            if "revised_plan" in decision:
                raise ValueError("Unexpected revised_plan when needs_revision is false")
            fields["status"] = "kept_first_draft"
    except (ValueError, RecursionError) as error:
        fields.update(status="parse_failed", error=str(error))
    emit("self_refine_decision", **fields)
    return final


def _raw_fields(raw, draft_format):
    return {
        "raw": raw,
        "raw_sha256": sha256(raw.encode()).hexdigest(),
        "draft_format": draft_format,
    }


def _encode(interpreted):
    if interpreted.candidate is None:
        return EncodedStructure(
            interpreted.raw,
            WORKFLOW_DSL_VERSION,
            issue=interpreted.issue,
            issue_evidence=interpreted.issue_evidence,
        )
    return encode_structure(
        interpreted.candidate,
        raw=interpreted.raw,
        evidence=interpreted.evidence,
        action_specs=NATIVE_ACTION_PORTS[interpreted.task],
    )


def _record_encoding(emit, encoded):
    emit("encoding", **asdict(encoded))


def _validated_dsl(task, first, draft, call, emit):
    for version in (1, 2):
        parsed = interpret_plan(
            draft,
            format="dsl",
            task=task,
            first_page=first,
            dsl_version=WORKFLOW_DSL_VERSION,
        )
        encoded = _encode(parsed)
        verdict = validate_port_plan(
            encoded, task=task, first_screen=first, version=PORT_VALIDATOR_VERSION
        )
        emit(
            "validation",
            version=version,
            validator_version=PORT_VALIDATOR_VERSION,
            **asdict(verdict),
        )
        if verdict.decision.startswith("accept"):
            return parsed, encoded, None
        if verdict.decision == "reject":
            return None, None, "validator_reject"
        if version == 1:
            common = build_generation_input(task, first, REMOVE_TEMPLATE).messages
            draft = call(
                "tgvp_revision", build_port_revision_messages(common, draft, verdict)
            )
            emit("revision", **_raw_fields(draft, "dsl"))
    return None, None, "revision_exhausted"


class RequestFailed(Exception):
    def __init__(self, status):
        self.status = status
        super().__init__(status)


def plan(task, first, route, call, emit=lambda *args, **kwargs: None):
    """Return (interpretation, encoding, failure) using a caller-supplied reply source."""
    generation = build_generation_input(task, first, FULL, route)
    raw = (
        generation.raw
        if generation.raw is not None
        else call("first_draft", generation.messages)
    )
    emit("first_draft", **_raw_fields(raw, "dsl"))
    return _validated_dsl(task, first, raw, call, emit)
