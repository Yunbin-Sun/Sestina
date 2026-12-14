"""以任务条件与实际执行证据判定交付稿。"""

from __future__ import annotations

from .miniwob_env import CHECKBOX_TASKS, SEARCH_TASK, SPINNER_TASK, TABLE_TASK, PageView
from .native_task_references import SEARCH_INSTRUCTION, SPINNER_INSTRUCTION
from .plan_structure import PlanStructure

RULE_VERSION = "delivery-assessment-v1"


def assess_delivery(
    task: str, page: PageView, graph: PlanStructure | None, issue, issue_location,
    actions: list[dict], stop: dict | None, outcome: dict | None, reference: dict,
) -> dict:
    """只对已送执行的原文调用。轨迹不能证明的路线或执行分支保留未知。"""
    findings = []
    verification = []
    nodes = {node.id: node for node in graph.nodes} if graph else {}
    stop_code = stop["stop"]["code"] if stop else None
    terminal = outcome.get("terminal") or {} if outcome else {}
    native_success = terminal.get("raw_reward") == 1 and terminal.get("reason") != "timed out"

    def add(code, expected, actual, *, locations=(), events=()):
        findings.append({
            "code": code, "expected": expected, "actual": actual,
            "locations": locations, "event_sequences": [event["seq"] for event in events if event],
        })

    def verified(code, expected, actual, events):
        verification.append({
            "code": code, "expected": expected, "actual": actual,
            "event_sequences": [event["seq"] for event in events if event],
        })

    def evidence(event, port=None):
        node = nodes.get(event["action"]["step_id"])
        if node is None:
            return ()
        return next((item.evidence for item in node.inputs if item.name == port), node.evidence)

    # 解释器不支持的写法仍可能表达合法计划。语法错误须有对应的交付后停点。
    if stop_code == "interpretation_failed" and issue and issue.code in {"invalid_json", "duplicate_key"}:
        add("invalid_format", "有效 JSON", issue.message,
            locations=() if issue_location is None else (issue_location,), events=(stop,))
    if stop_code == "invalid_reference" and issue and issue.code == "unknown_source":
        add("wrong_source", "已声明的上游步骤", issue.message,
            locations=() if issue_location is None else (issue_location,), events=(stop,))
    if stop and not native_success:
        step = nodes.get(stop["stop"]["step_id"])
        if step:
            if stop_code == "missing_slot":
                for binding in graph.slot_bindings:
                    if binding.target == step.id and (not binding.declared or graph.slots[binding.name].value is None):
                        add("missing_slot", binding.name, None, locations=binding.evidence, events=(stop,))
            elif stop_code == "invalid_input":
                ports = [p for p in step.inputs if p.present != (p.expected_type is not None)]
                for port in ports:
                    code = "missing_slot" if not port.present else "execution_precondition"
                    add(code, port.expected_type, port.name, locations=port.evidence, events=(stop,))
                if not ports and task != SEARCH_TASK:
                    add("execution_precondition", "动作与端口符合公共规格", stop["stop"]["detail"],
                        locations=step.evidence, events=(stop,))
            elif stop_code in {"invalid_value", "invalid_output", "invalid_reference", "stale_page", "missing_target"}:
                code = {
                    "invalid_value": "wrong_type", "invalid_output": "wrong_type",
                    "invalid_reference": "wrong_source", "stale_page": "execution_precondition",
                    "missing_target": "execution_precondition",
                }[stop_code]
                if stop_code == "invalid_value" and " requires " not in (stop["stop"]["detail"] or ""):
                    code = "execution_precondition"
                add(code, "本步满足公共动作与数据前提", stop["stop"]["detail"],
                    locations=step.evidence, events=(stop,))

    executed = {}
    dependencies = []
    bindings_by_target = {}
    if graph:
        for binding in graph.bindings:
            bindings_by_target.setdefault(binding.target, []).append(binding)
    for event in actions:
        action = event["action"]
        for binding in bindings_by_target.get(action["step_id"], ()):
            if binding.via_case is not None and binding.source != action["source_step"]:
                continue
            producer = executed.get(binding.source)
            if producer is None or binding.site.kind == "guard":
                continue
            dependencies.append((binding, producer, event))
            if (not binding.site.arguments and binding.site.port_type and binding.source_type
                    and binding.source_type != binding.site.port_type):
                add("wrong_type", binding.site.port_type, binding.source_type,
                    locations=binding.evidence, events=(producer, event))
        executed[action["step_id"]] = event

    goal_satisfied = None
    dispatched = [event for event in actions if event["action"]["dispatched"]]
    submit = next((event for event in reversed(dispatched) if event["action"]["role"] == "submit_button"), None)
    if task in CHECKBOX_TASKS and submit is not None:
        targets = set(reference.get("checkbox_targets", ()))
        controls = submit["action"]["before"]["controls"]
        if "checkbox_targets" in reference and targets <= {
            control["label"] for control in controls if control["role"] == "target_checkbox"
        }:
            checked = {c["label"] for c in controls if c["role"] == "target_checkbox" and c["value"] is True}
            goal_satisfied = targets == checked
            if goal_satisfied:
                verified("checkbox_selection", sorted(targets), sorted(checked), [*dispatched])
            else:
                extra = [e for e in dispatched if e["action"]["role"] == "target_checkbox"
                         and e["action"]["target"]["label"] in checked - targets]
                add("wrong_selection", sorted(targets), sorted(checked),
                    locations=tuple(loc for e in extra for loc in evidence(e, "label")) + evidence(submit),
                    events=(*extra, submit))
    elif task == SPINNER_TASK and submit is not None and (target := SPINNER_INSTRUCTION.fullmatch(page.instruction)):
        expected = int(target[1])
        observed = next((c["value"] for c in submit["action"]["before"]["controls"] if c["role"] == "spinner"), None)
        if isinstance(observed, str) and observed.lstrip("-").isdecimal():
            goal_satisfied = int(observed) == expected
            if goal_satisfied:
                verified("spinner_target", expected, int(observed), (submit,))
            else:
                add("wrong_value", expected, int(observed), locations=evidence(submit), events=(submit,))
    elif task == TABLE_TASK and submit is not None:
        values = {c.label: c.value for c in page.controls if c.role == "table_row"}
        expected = {c.label: values[c.label] for c in page.controls if c.role == "table_answer_field"
                    and c.label in values and isinstance(values[c.label], str)}
        observed = {c["label"]: c["value"] for c in submit["action"]["before"]["controls"]
                    if c["role"] == "table_answer_field"}
        fills = {e["action"]["target"]["label"]: e for e in dispatched
                 if e["action"]["role"] == "table_answer_field" and e["seq"] < submit["seq"]}
        if expected and expected.keys() == observed.keys():
            goal_satisfied = expected == observed
            for label, value in expected.items():
                fill = fills.get(label)
                if observed[label] != value:
                    add("wrong_value" if fill else "missing_slot", {label: value}, {label: observed[label]},
                        locations=evidence(fill, "text") if fill else evidence(submit), events=(fill, submit))
                else:
                    verified("table_field", {label: value}, {label: observed[label]}, (fill, submit))
            final_writes = {e["seq"] for e in fills.values()}
            for binding, producer, consumer in dependencies:
                write, read = consumer["action"], producer["action"]
                if (consumer["seq"] in final_writes and binding.site.kind == "input"
                        and binding.site.port == "text" and read["role"] == "table_row"
                        and binding.output_path == ("value",)):
                    label = write["target"]["label"]
                    if read["target"]["label"] != label:
                        add("wrong_source", label, read["target"]["label"],
                            locations=binding.evidence, events=(producer, consumer))
                    else:
                        verified("table_transfer", label, read["target"]["label"], (producer, consumer))
    elif task == SEARCH_TASK and (target := SEARCH_INSTRUCTION.fullmatch(page.instruction)):
        query, requested_rank = target[1], int(target[2])
        box = None
        for search in dispatched:
            action = search["action"]
            if action["role"] == "search_button":
                box = next((c for c in action["before"]["controls"] if c["role"] == "search_box"), None)
            elif action["role"] == "result_link" and box is not None:
                controls = action["before"]["controls"]
                active = next((int(c["label"]) for c in controls
                               if c["role"] == "page_number" and c["value"] is True), None)
                links = [c for c in controls if c["role"] == "result_link"]
                index = next((i for i, c in enumerate(links, 1) if c["ref"] == action["target"]["ref"]), None)
                if active is None or index is None or len(links) != 3:
                    continue
                rank = (active - 1) * 3 + index
                correct_query = box["value"].lower() == query.lower()
                goal_satisfied = correct_query and rank == requested_rank
                if not correct_query:
                    entered = next((e for e in reversed(dispatched) if e["seq"] < search["seq"]
                                    and e["action"]["role"] == "search_box"), None)
                    add("wrong_value", query, box["value"], locations=evidence(entered, "text") if entered else (),
                        events=(entered, search))
                if rank != requested_rank:
                    add("wrong_value", requested_rank, rank, locations=evidence(search, "index"), events=(search,))
                if goal_satisfied:
                    verified("search_result", {"query": query, "rank": requested_rank},
                             {"query": box["value"], "rank": rank}, (search,))
                break

    if (goal_satisfied is None and stop_code == "plan_complete_without_terminal" and not terminal
            and task in (*CHECKBOX_TASKS, TABLE_TASK, SPINNER_TASK) and submit is None):
        add("execution_precondition", "计划执行完成前提交", "已执行完全部可运行步骤", events=(stop,))

    if (goal_satisfied is False and native_success) or (
        goal_satisfied is True and terminal and not native_success and terminal.get("reason") != "timed out"
    ):
        verdict, reason = "unknown", "evidence_conflict"
    elif findings:
        verdict, reason = "error", findings[0]["code"]
    elif goal_satisfied and native_success and graph is not None:
        verdict, reason = "correct", "conditions_verified"
    else:
        verdict = "unknown"
        reason = "unresolved_draft" if graph is None else (stop_code or "insufficient_evidence")
        if terminal.get("reason") == "timed out":
            reason = "native_timeout"
    return {
        "verdict": verdict, "reason": reason, "findings": findings, "verified_conditions": verification,
        "reference_route": reference.get("route"),
    }
