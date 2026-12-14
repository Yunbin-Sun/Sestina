"""Validate unchanged browser data transfers by their public record and port declarations."""

from __future__ import annotations

from collections import defaultdict

from .kbs_openapps_intent import TransferIntent, public_intent
from .miniwob_env import PageView
from .plan_adaptation import interpret_plan
from .plan_dsl import WORKFLOW_DSL_VERSION, Operation, OutputRef, SlotRef, field_path
from .plan_structure import ActionSpecs, EncodedStructure, encode_structure
from .plan_validation import ValidationIssue, ValidationResult
from .port_validation import PORT_VALIDATOR_VERSION, validate_port_plan


def source_issues(plan, graph, specs: ActionSpecs, intent: TransferIntent) -> list[ValidationIssue]:
    """Check every producer that can supply the declared sink, including branch-selected refs."""
    steps = {step.id: step for step in plan.steps}
    upstream = defaultdict(list)
    for edge in graph.bindings:
        if edge.site.kind == "input":
            upstream[edge.target, edge.site.port, edge.site.arguments].append(edge)

    def literal(expr):
        return plan.slots[expr.name].value if isinstance(expr, SlotRef) else expr

    def in_record(node, role, label, visited):
        # Follow only page values used by this read. A coincidental earlier selection
        # elsewhere in the plan is not evidence of the read's record identity.
        if node.role == role:
            return literal(node.inputs.get("label")) == label
        if node.id in visited:
            return False
        edges = upstream[node.id, "page", ()]
        return bool(edges) and all(
            edge.source_type == "page_view"
            and in_record(steps[edge.source], role, label, visited | {node.id}) for edge in edges
        )

    def identity_ref(expr, position=()):
        # Empty string concatenations preserve the value verbatim. Any non-empty
        # prefix/suffix, other transformation, or literal cannot prove an exact copy.
        if isinstance(expr, OutputRef):
            return position
        if isinstance(expr, Operation) and expr.op == "concat":
            left, right = expr.args
            if literal(left) == "":
                return identity_ref(right, (*position, 1))
            if literal(right) == "":
                return identity_ref(left, (*position, 0))
        return None

    issues = []
    selectors = dict(intent.selectors)
    seen = set()
    for index, node in enumerate(plan.steps):
        spec = specs[node.action, node.role]
        label = literal(node.inputs.get("label"))
        path = f"/steps/{index}/inputs"
        if node.role in selectors and label != selectors[node.role]:
            issues.append(ValidationIssue("task_mismatch", "error", f"{path}/label", node.id,
                                          {"expected_label": selectors[node.role]}))
        for binding in intent.bindings:
            port = binding.target_port
            if node.action != "input" or label != binding.target_label or port not in spec.inputs:
                continue
            seen.add(binding)
            position = identity_ref(node.inputs[port])
            edges = upstream[node.id, port, position] if position is not None else ()
            ref_path = field_path(path, port)
            if position is not None:
                ref_path += "".join(f"/args/{i}" for i in position) + "/ref/0"
            for edge in edges or (None,):
                read = steps[edge.source] if edge else None
                actual = literal(read.inputs.get("label")) if read else None
                if (read and read.action == "read" and actual == binding.source_label
                        and edge.output_path == (binding.source_port,)
                        and specs[read.action, read.role].outputs[binding.source_port] == spec.inputs[port]
                        and all(in_record(read, role, required, set()) for role, required in binding.record)):
                    continue
                issues.append(ValidationIssue("wrong_source", "error", ref_path, node.id, {
                    "source_step": read.id if read else None, "source_label": actual if isinstance(actual, str) else None,
                    "expected_label": binding.source_label, "expected_output": binding.source_port,
                    "expected_record": dict(binding.record), "target_label": binding.target_label,
                }))
    missing = sorted(binding.target_label for binding in intent.bindings if binding not in seen)
    if missing:
        issues.append(ValidationIssue("task_mismatch", "error", "/steps", None, {"missing_fields": missing}))
    return issues


def validate(raw: str, first: PageView, specs: ActionSpecs, *, source_intent: TransferIntent | None = None):
    """Run the common port validator and check the declared transfers independently of retrieval."""
    parsed = interpret_plan(raw, format="dsl", task="openapps", first_page=first, dsl_version=WORKFLOW_DSL_VERSION)
    plan = parsed.candidate
    if plan is None:
        structure = EncodedStructure(raw, WORKFLOW_DSL_VERSION, issue=parsed.issue,
                                     issue_evidence=parsed.issue_evidence)
    else:
        structure = encode_structure(plan, raw=raw, action_specs=specs)
    verdict = validate_port_plan(structure, task="openapps", first_screen=first,
                                 version=PORT_VALIDATOR_VERSION, action_specs=specs)
    if verdict.decision not in {"accept", "accept_with_warning"}:
        return plan, structure, verdict
    intent = source_intent if source_intent is not None else public_intent(first.instruction)
    extra = (source_issues(plan, structure.graph, specs, intent) if intent is not None else
             [ValidationIssue("unrecognized_instruction", "error", "/steps", None,
                              {"detail": "No public source declaration for this instruction"})])
    if extra:
        verdict = ValidationResult("revise", (*verdict.issues, *extra))
    return plan, structure, verdict
