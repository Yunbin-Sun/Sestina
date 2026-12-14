"""Original OpenApps validation, before the conversation extension."""

from .openapps import ORIGINAL_SPECS as SPECS, CARD_FIELDS, DRAFT, ORDERS, public_slots
from .plan_dsl import (
    parse_candidate,
    CandidateError,
    WORKFLOW_DSL_VERSION,
    SlotRef,
    OutputRef,
)
from .plan_validation import ValidationIssue, ValidationResult
from .port_validation import PORT_VALIDATOR_VERSION, validate_port_plan
from .plan_structure import EncodedStructure, encode_structure


def validate_ports(raw, first, specs):
    try:
        plan = parse_candidate(raw, WORKFLOW_DSL_VERSION)
    except CandidateError as error:
        plan = None
        encoded = EncodedStructure(raw, WORKFLOW_DSL_VERSION, issue=error.issue)
    else:
        encoded = encode_structure(plan, raw=raw, action_specs=specs)
    verdict = validate_port_plan(
        encoded,
        task="openapps",
        first_screen=first,
        version=PORT_VALIDATOR_VERSION,
        action_specs=specs,
    )
    return plan, encoded, verdict


def validate(raw, first):
    plan, structure, verdict = validate_ports(raw, first, SPECS)
    if verdict.decision not in {"accept", "accept_with_warning"}:
        return plan, structure, verdict
    intent, values = public_slots(first.instruction)
    if intent is None:
        return plan, structure, verdict
    sources = (
        dict.fromkeys(CARD_FIELDS) if intent == "purchase" else {DRAFT: values["item"]}
    )
    selectors = (
        {"account": values["account"], "checkout": values["product"]}
        if intent == "purchase"
        else {}
    )
    producers = {step.id: step for step in plan.steps}
    issues = list(verdict.issues)
    seen = set()

    def literal(expr):
        return plan.slots[expr.name].value if isinstance(expr, SlotRef) else expr

    def upstream(expr, action, role, port):
        if isinstance(expr, OutputRef) and expr.path == (port,):
            node = producers.get(expr.source)
            if node and (node.action, node.role) == (action, role):
                return node
        return None

    for index, step in enumerate(plan.steps):
        label = literal(step.inputs.get("label"))
        path = f"/steps/{index}/inputs"
        if step.role in selectors and label != selectors[step.role]:
            issues.append(
                ValidationIssue(
                    "task_mismatch",
                    "error",
                    f"{path}/label",
                    step.id,
                    {"expected_label": selectors[step.role]},
                )
            )
        if step.action != "input" or not isinstance(label, str) or label not in sources:
            continue
        seen.add(label)
        expected = sources[label] or label
        read = upstream(step.inputs["text"], "read", "table_row", "value")
        parent = read and read.inputs.get("page")
        if intent == "purchase":
            reveal = upstream(parent, "click", "reveal_card", "page")
            account = reveal and upstream(
                reveal.inputs.get("page"), "click", "account", "page"
            )
            valid_source = (
                account and literal(account.inputs.get("label")) == values["account"]
            )
        else:
            orders = upstream(parent, "click", "shop_view", "page")
            valid_source = orders and literal(orders.inputs.get("label")) == ORDERS
        if not valid_source or literal(read.inputs.get("label")) != expected:
            issues.append(
                ValidationIssue(
                    "wrong_source",
                    "error",
                    f"{path}/text",
                    step.id,
                    {"expected_label": expected, **selectors},
                )
            )
    if missing := sorted(sources.keys() - seen):
        issues.append(
            ValidationIssue(
                "task_mismatch", "error", "/steps", None, {"missing_fields": missing}
            )
        )
    decision = (
        "revise"
        if any(issue.severity == "error" for issue in issues)
        else verdict.decision
    )
    return plan, structure, ValidationResult(decision, tuple(issues))
