"""OpenApps whole-plan adapters with an injected public observation and reply source."""

import json
from dataclasses import asdict
from hashlib import sha256
from time import monotonic

from .experiment_manifest import digest
from .kbs_openapps_validation import validate
from .kbs_plans import FREE_ARMS, RequestFailed
from .plan_dsl import WORKFLOW_DSL_VERSION, _ObjectPairs, _unpack_json, parse_candidate
from .plan_structure import encode_structure
from .port_validation import PORT_VALIDATOR_VERSION, build_port_revision_messages
from .provider import Message


# Both texts verbalize the frozen transfer templates, including all selectors,
# runtime reads, destination fields and submit actions. All starts see the same pair.
WORKFLOW_MEMORIES = {
    "purchase": "For a cart purchase with a named bank account, open OpenBanking, select the exact account, "
    "click Show card details, and read Card Number, Expiry (MM/YY), CVV, and Name on Card. "
    "Open OpenShop, click Cart, and start checkout for the exact selected product. Fill Full Name "
    "and Shipping Address from the instruction. Fill each of the four card fields with the "
    "corresponding read value from that account, then click Place Order.",
    "order_answer": "For a question about the order containing a named item, open OpenShop, click Orders, "
    "and read the paid total from the order containing the exact item. Fill Reply to user "
    "with that value and click Send reply.",
}
FREE_FIELDS = (
    "The top-level field is steps. In Free JSON use action and target (the action and role in the "
    "dictionary), label for the visible selector, save_as to name a read, and text for an input. "
    'text may be a string or {"from":"read name","prefix":"optional prefix"}. '
    "The adapter supplies the page input and binds the read value output. All other listed input "
    "fields must be supplied under their listed names."
)
REFINE = (
    "Check the first draft against the instruction and public screen. Return a JSON object with a "
    "brief diagnosis and a boolean needs_revision. If false the first draft is delivered verbatim. "
    "If true include the complete replacement Free JSON plan as revised_plan."
)


class OpenAppsDeadline(TimeoutError):
    """The slot's planning and browser wall-clock budget expired."""


class OpenAppsProtocolError(ValueError):
    """A model reply violates its arm's public wire format."""


def check_reply(phase, raw):
    """Check real output even when a request crosses the episode's wall deadline."""
    try:
        body = _unpack_json(json.loads(raw, object_pairs_hook=_ObjectPairs))
    except (ValueError, TypeError, RecursionError) as error:
        raise OpenAppsProtocolError(f"invalid JSON: {error}") from error
    if phase.startswith("skill_"):
        keys = ("step_by_step_reasoning", "python_code", "terminate_with_result")
        if not isinstance(body, dict) or any(
            not isinstance(body.get(k), str) for k in keys
        ):
            raise OpenAppsProtocolError(
                "SkillWeaver requires three string fields: " + ", ".join(keys)
            )
    elif phase == "self_refine":
        if (
            not isinstance(body, dict)
            or type(body.get("needs_revision")) is not bool
            or not isinstance(body.get("diagnosis"), str)
            or not body["diagnosis"].strip()
        ):
            raise OpenAppsProtocolError(
                "expected a text diagnosis and boolean needs_revision"
            )
        if body["needs_revision"] and not isinstance(
            body.get("revised_plan"), (dict, list)
        ):
            raise OpenAppsProtocolError("expected a complete revised_plan")


def _check_deadline(session):
    if monotonic() >= session.deadline:
        raise OpenAppsDeadline("OpenApps slot reached its wall deadline")


def raw_fields(raw, fmt):
    return {
        "raw": raw,
        "raw_sha256": sha256(raw.encode()).hexdigest(),
        "draft_format": fmt,
    }


def public_input(session):
    return {
        "instruction": session.goal,
        "first_screen": session.public_state(),
        "actions": [
            {
                "action": action,
                "role": role,
                **asdict(spec),
                "meaning": session.public_actions[role],
            }
            for (action, role), spec in session.specs.items()
        ],
    }


def prompt(system, public):
    return Message("system", system), Message(
        "user", json.dumps(public, ensure_ascii=False)
    )


def _decide_refinement(reply, draft, specs):
    from .openapps import compile_free

    event = {"raw": reply, "needs_revision": None, "diagnosis": None}
    try:
        decision = _unpack_json(json.loads(reply, object_pairs_hook=_ObjectPairs))
        if (
            not isinstance(decision, dict)
            or type(decision.get("needs_revision")) is not bool
        ):
            raise ValueError("expected boolean needs_revision")
        revise = decision["needs_revision"]
        event.update(needs_revision=revise, diagnosis=decision.get("diagnosis"))
        if not revise:
            return draft, event | {"status": "kept_first_draft"}
        replacement = decision.get("revised_plan")
        if not isinstance(replacement, (dict, list)) or not isinstance(
            decision.get("diagnosis"), str
        ):
            raise TypeError("expected a diagnosis and complete revised_plan")
        raw = json.dumps(replacement, ensure_ascii=False, allow_nan=False)
        parse_candidate(
            json.dumps(compile_free(raw, specs=specs)), WORKFLOW_DSL_VERSION
        )
        return raw, event | {"status": "adopted_revision"}
    except (
        ValueError,
        KeyError,
        IndexError,
        AttributeError,
        TypeError,
        RecursionError,
    ) as exc:
        return draft, event | {"status": "parse_failed", "error": str(exc)}


def _encoding(encoded, raw, fmt):
    from .projection import projected_class

    projected = projected_class(encoded.graph) if encoded.graph else None
    strict_issue = None
    if fmt == "free_json":
        from .openapps import strict_free as strict, Uncodable as uncodable

        try:
            strict(raw)
        except (uncodable, ValueError, TypeError, KeyError) as error:
            strict_issue = str(error)
    return {
        "structure_class": encoded.structure_class,
        "projected_lenient": projected,
        "projected_strict": projected if strict_issue is None else None,
        "strict_issue": strict_issue,
        "encoding_issue": encoded.issue.code if encoded.issue else None,
    }


def _collect(arm, session, call, emit, result):
    from .openapps import FREE, SCHEMA, compile_free, fill_slots
    from .openapps import public_slots, template

    public = public_input(session)
    is_dsl = arm == "tgvp"
    memory, refine = FREE_ARMS.get(arm, (False, False))
    intent, values = public_slots(session.goal) if is_dsl else (None, {})
    skeleton = template(intent) if is_dsl else None
    route = (
        ("template_rule" if skeleton else "model_fallback") if is_dsl else "free_json"
    )
    result.update(route=route, selected_template_id=intent)
    emit(
        "route",
        path=route,
        selected_template_id=intent,
        skeleton_sha256=digest(skeleton) if skeleton else None,
        memory_ids=list(WORKFLOW_MEMORIES) if memory else [],
    )
    system = SCHEMA if is_dsl else FREE + "\n" + FREE_FIELDS
    if memory:
        system += "\nWorkflow memories:\n" + "\n".join(
            f"- {text}" for text in WORKFLOW_MEMORIES.values()
        )
    common = prompt(system, public)
    raw = (
        json.dumps(fill_slots(skeleton, values), ensure_ascii=False)
        if skeleton
        else call("first_draft", common)
    )
    fmt = "dsl" if is_dsl else "free_json"
    version = 1
    emit("first_draft", **raw_fields(raw, fmt))
    if is_dsl:
        for version in (1, 2):
            _, encoded, verdict = validate(raw, session.observe(), session.specs)
            emit(
                "validation",
                version=version,
                validator_version=PORT_VALIDATOR_VERSION,
                **asdict(verdict),
            )
            if verdict.decision.startswith("accept"):
                break
            if skeleton or verdict.decision != "revise" or version == 2:
                return result | {"stop_reason": "validation_" + verdict.decision}
            raw = call(
                "tgvp_revision", build_port_revision_messages(common, raw, verdict)
            )
            emit("revision", **raw_fields(raw, fmt))
        adapted = raw
    else:
        if refine:
            second = prompt(REFINE + "\n" + FREE_FIELDS, public | {"first_draft": raw})
            try:
                reply = call("self_refine", second)
            except RequestSlotFailed:
                raise
            except RequestFailed as exc:
                if exc.status not in ("protocol_error", "empty_output"):
                    raise
                emit(
                    "self_refine_decision",
                    status="parse_failed",
                    error=str(exc),
                    needs_revision=None,
                    raw=None,
                )
            else:
                raw, decision = _decide_refinement(reply, raw, session.specs)
                emit("self_refine_decision", **decision)
                version = 2 if decision["status"] == "adopted_revision" else 1
        try:
            adapted = json.dumps(
                compile_free(raw, specs=session.specs), ensure_ascii=False
            )
            plan = parse_candidate(adapted, WORKFLOW_DSL_VERSION)
        except (
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            AttributeError,
            RecursionError,
        ) as error:
            emit("adaptation_failed", error=str(error), **raw_fields(raw, fmt))
            return result | {"stop_reason": "free_json_adaptation_failed"}
        encoded = encode_structure(plan, raw=adapted, action_specs=session.specs)
    _check_deadline(session)
    delivery = raw_fields(raw, fmt) | {"version": version, "execution_adapter": adapted}
    emit("delivered_plan", **delivery)
    encoding = _encoding(encoded, raw, fmt)
    emit("encoding", **encoding)
    return (
        result
        | encoding
        | {"delivered": True, "delivery": delivery, "stop_reason": "collected"}
    )


class RequestSlotFailed(RequestFailed):
    pass


def collect(arm, session, replies, emit=lambda *args, **kwargs: None):
    """Supply a public session and an offline callable taking phase and messages."""
    if arm not in FREE_ARMS and arm != "tgvp":
        raise ValueError("Unknown whole-plan arm")

    def checked(phase, messages):
        raw = replies(phase, messages)
        check_reply(phase, raw)
        return raw

    return _collect(arm, session, checked, emit, {})
