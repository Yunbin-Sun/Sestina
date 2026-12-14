"""公开任务理解、只读模板检索与实例化。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Literal, TypeAlias

from .miniwob_env import PageView
from .plan_dsl import WORKFLOW_DSL_VERSION
from .plan import DSL_VERSION, EncodedCandidate, JSONValue, encode_candidate


Intent: TypeAlias = Literal["select_checkboxes", "search_and_open_result", "login", "find_tree_item", "adjust_spinner", "find_word"]
SlotValue: TypeAlias = tuple[str, ...] | str | int
FallbackCode: TypeAlias = Literal[
    "unrecognized_instruction", "no_applicable_template", "below_threshold", "instantiation_failed"
]

_CHECKBOX = re.compile(r"Select ([A-Za-z0-9]+(?:, [A-Za-z0-9]+)*) and click Submit\.")
_SEARCH = re.compile(
    r'Use the textbox to enter "([^"]+)" and press "Search", '
    r'then find and click the ([1-9][0-9]*(?:st|nd|rd|th)) search result\.'
)
_CHECKBOX_RECIPE = "check_each_target_then_submit_after_all"
_CHECKBOX_SUBMIT = "click:submit_button"
_CHECKBOX_OUTPUT = "submit_selected_targets"
_CHECKBOX_STEPS = ("check:target_checkbox", "dependency:submit_after_checks")
_SEARCH_STRUCTURE = (
    "input:search_box", "click:search_button", "click:result_link", "dependency:search_after_input",
    "dependency:result_from_page", "capability:pagination", "output:click_requested_result",
)
_WORD_STRUCTURE = ("read:paragraph", "input:answer_field", "click:submit_button", "dependency:word_to_answer")
_SPINNER_STRUCTURE = ("read:spinner", "click:spinner_up", "click:spinner_down", "click:submit_button", "dependency:check_each_value")
_WORKFLOW_INSTRUCTIONS = (
    (re.compile(r'Enter the username "([^"]+)" and the password "([^"]+)" into the text fields and press login\.'),
     "login", ("username", "password"), ("input:username_field", "input:password_field", "click:submit_button"),
     "Enter username and password and press login."),
    (re.compile(r'Navigate through the file tree\. Find and click on the folder or file named "([^"]+)"\.'),
     "find_tree_item", ("target_name",), ("read:tree", "click:folder_toggle", "click:tree_item"),
     "Navigate through the file tree. Find and click on the named folder or file."),
    (re.compile(r'Select (-?\d+) with the spinner and hit Submit\.'), "adjust_spinner", ("target_value",),
     (*_SPINNER_STRUCTURE, "output:submit_target_value"), "Select with the spinner and hit Submit."),
    (re.compile(r'Find the (\d+)(?:st|nd|rd|th) word in the paragraph, type that into the textbox and press "Submit"\.'),
     "find_word", ("word_index",), (*_WORD_STRUCTURE, "output:submit_paragraph_word"),
     "Find the word in the paragraph, type that into the textbox and press Submit."),
)
_FIRST_SCREEN_ACTIONS = {
    "check:target_checkbox": "target_checkbox",
    "click:submit_button": "submit_button",
    "input:search_box": "search_box",
    **{x: x.split(":")[1] for x in (*_WORD_STRUCTURE, *_SPINNER_STRUCTURE) if not x.startswith("dependency:")},
    "click:search_button": "search_button",
}


@dataclass(frozen=True, slots=True)
class TaskContext:
    first_screen: PageView
    intent: Intent | None
    slots: dict[str, SlotValue]
    required_structure: tuple[str, ...]
    semantic_text: str

    @property
    def instruction(self) -> str:
        return self.first_screen.instruction


@dataclass(frozen=True, slots=True)
class RequiredSlot:
    name: str
    type: str


@dataclass(frozen=True, slots=True)
class TemplateSource:
    task: str
    seed: int
    trace: str
    replay_instance: str


@dataclass(frozen=True, slots=True)
class Template:
    id: str
    version: str
    intent: Intent
    description: str
    required_slots: tuple[RequiredSlot, ...]
    capabilities: tuple[str, ...]
    output: str
    applicability: tuple[str, ...]
    recipe: str | None
    source: TemplateSource | None
    plan_raw: str | None = None
    additional_sources: tuple[TemplateSource, ...] = ()


@dataclass(frozen=True, slots=True)
class TemplateSnapshot:
    version: str
    templates: tuple[Template, ...]
    dsl_version: str = DSL_VERSION


@dataclass(frozen=True, slots=True)
class RetrievalConfig:
    version: str
    snapshot_path: Path
    semantic_weight: Fraction
    slot_weight: Fraction
    structure_weight: Fraction
    threshold: Fraction


@dataclass(frozen=True, slots=True)
class TemplateScore:
    template_id: str
    template_version: str
    semantic: Fraction
    slot: Fraction
    structure: Fraction
    total: Fraction


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    snapshot_version: str
    config_version: str
    threshold: Fraction
    ranked: tuple[TemplateScore, ...]
    selected: TemplateScore | None
    threshold_passed: bool


@dataclass(frozen=True, slots=True)
class Fallback:
    code: FallbackCode
    path: str | None = None
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class PlanningResult:
    context: TaskContext
    retrieval: RetrievalResult
    candidate: EncodedCandidate | None = None
    fallback: Fallback | None = None


@dataclass(frozen=True, slots=True)
class TemplateDraftResult:
    retrieval: RetrievalResult
    raw: str | None = None
    metadata: dict[str, JSONValue] | None = None
    fallback: Fallback | None = None


def _object(value: object, location: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{location} must be an object")
    return value


def _text(value: object, location: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{location} must be nonempty text")
    return value


def _array(value: object, location: str) -> list:
    if not isinstance(value, list):
        raise ValueError(f"{location} must be an array")
    return value


def load_config(path: Path) -> RetrievalConfig:
    """从 JSON 十进制数直接得到精确分数。"""
    data = _object(json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal), str(path))
    weights = _object(data.get("weights"), "weights")
    values = [weights.get(name) for name in ("semantic", "slot", "structure")] + [data.get("threshold")]
    if any(type(value) not in (int, Decimal) or not 0 <= value <= 1 for value in values):
        raise ValueError("weights and threshold must be numbers between 0 and 1")
    semantic, slot, structure, threshold = map(Fraction, values)
    if semantic + slot + structure != 1:
        raise ValueError("weights must sum to 1")
    return RetrievalConfig(
        _text(data.get("version"), "version"),
        path.parent / _text(data.get("snapshot"), "snapshot"),
        semantic, slot, structure, threshold,
    )


def _source(value: object, location: str) -> TemplateSource:
    item = _object(value, location)
    seed = item.get("seed")
    if type(seed) is not int or seed < 0:
        raise ValueError(f"{location}.seed must be a nonnegative integer")
    return TemplateSource(_text(item.get("task"), location), seed, _text(item.get("trace"), location),
                          _text(item.get("replay_instance"), location))


def load_snapshot(path: Path) -> TemplateSnapshot:
    """在文件边界把库解析成不可变的模板快照。"""
    data = _object(json.loads(path.read_text(encoding="utf-8")), str(path))
    version = _text(data.get("version"), "version")
    dsl_version = data.get("dsl_version", DSL_VERSION)
    if dsl_version not in (DSL_VERSION, WORKFLOW_DSL_VERSION):
        raise ValueError("Unsupported template DSL version")
    templates = []
    for index, value in enumerate(_array(data.get("templates"), "templates")):
        location = f"templates[{index}]"
        record = _object(value, location)
        template_id = _text(record.get("id"), f"{location}.id")
        intent = record.get("intent")
        if intent not in ("select_checkboxes", "search_and_open_result", "find_word", "adjust_spinner"):
            raise ValueError(f"{location}.intent is unsupported")

        slots = []
        for value in _array(record.get("required_slots"), f"{location}.required_slots"):
            slot = _object(value, f"{location}.required_slots[]")
            name = _text(slot.get("name"), f"{location}.required_slots[].name")
            kind = slot.get("type")
            if kind not in ("text", "text_list", "positive_int", "int"):
                raise ValueError(f"{location}.required_slots[{name!r}].type is unsupported")
            slots.append(RequiredSlot(name, kind))
        if len({slot.name for slot in slots}) != len(slots):
            raise ValueError(f"{location}.required_slots has duplicate names")

        recipe = record.get("recipe")
        capabilities = tuple(_text(item, f"{location}.capabilities[]") for item in
                             _array(record.get("capabilities"), f"{location}.capabilities"))
        output = _text(record.get("output"), f"{location}.output")
        source = None
        plan_raw = None
        additional_sources = ()
        if recipe is not None:
            recipes = {
                _CHECKBOX_RECIPE: ("select_checkboxes", [RequiredSlot("targets", "text_list")],
                                   {*_CHECKBOX_STEPS, _CHECKBOX_SUBMIT}, _CHECKBOX_OUTPUT),
                "bind_paragraph_word": ("find_word", [RequiredSlot("word_index", "positive_int")],
                                        set(_WORD_STRUCTURE), "submit_paragraph_word"),
                "step_until_target": ("adjust_spinner", [RequiredSlot("target_value", "int")],
                                      set(_SPINNER_STRUCTURE), "submit_target_value"),
            }
            if recipes.get(recipe) != (intent, slots, set(capabilities), output):
                raise ValueError(f"{location}.recipe disagrees with the supported expansion")
            source = _source(record.get("source"), f"{location}.source")
            additional_sources = tuple(_source(x, f"{location}.additional_sources")
                                       for x in _array(record.get("additional_sources", []), location))
            if recipe != _CHECKBOX_RECIPE:
                blueprint = _object(record.get("plan"), f"{location}.plan")
                if blueprint.get("slots") != {slot.name: {"role": slot.name, "type": slot.type} for slot in slots}:
                    raise ValueError(f"{location}.plan requires the declared unbound slots")
                plan_raw = json.dumps(blueprint, ensure_ascii=False)
                if (encoded := encode_candidate(plan_raw, dsl_version=dsl_version, classify=False)).issue:
                    raise ValueError(f"{location}.plan: {encoded.issue}")
        applicability = tuple(_text(item, f"{location}.applicability[]") for item in
                              _array(record.get("applicability"), f"{location}.applicability"))
        templates.append(Template(
            template_id, _text(record.get("version"), f"{location}.version"), intent,
            _text(record.get("description"), f"{location}.description"), tuple(slots), capabilities,
            output, applicability, recipe, source, plan_raw, additional_sources,
        ))
    if len({template.id for template in templates}) != len(templates):
        raise ValueError("templates has duplicate IDs")
    return TemplateSnapshot(version, tuple(templates), dsl_version)


def understand_task(first_screen: PageView) -> TaskContext:
    """只从固定题型的公开指令读取槽值，两种方法共用。"""
    instruction = first_screen.instruction
    if match := _CHECKBOX.fullmatch(instruction):
        targets = () if match[1] == "nothing" else tuple(match[1].split(", "))
        required = (_CHECKBOX_SUBMIT, f"output:{_CHECKBOX_OUTPUT}") + (_CHECKBOX_STEPS if targets else ())
        semantic_text = instruction[:match.start(1)] + instruction[match.end(1):]
        return TaskContext(first_screen, "select_checkboxes", {"targets": targets}, required, semantic_text)

    if match := _SEARCH.fullmatch(instruction):
        query, ordinal = match.groups()
        semantic_text = (
            instruction[:match.start(1)] + instruction[match.end(1):match.start(2)] + instruction[match.end(2):]
        )
        return TaskContext(first_screen, "search_and_open_result",
                           {"query": query, "rank": int(ordinal[:-2])}, _SEARCH_STRUCTURE, semantic_text)

    for pattern, intent, names, structure, description in _WORKFLOW_INSTRUCTIONS:
        if match := pattern.fullmatch(instruction):
            slots = {name: int(value) if name in ("target_value", "word_index") else value
                     for name, value in zip(names, match.groups())}
            return TaskContext(first_screen, intent, slots, structure, description)
    return TaskContext(first_screen, None, {}, (), instruction)


def _bindable(slot: RequiredSlot, context: TaskContext) -> bool:
    value = context.slots.get(slot.name)
    if slot.type == "text_list":
        return isinstance(value, tuple) and all(isinstance(item, str) and item.strip() for item in value)
    if slot.type == "text":
        return isinstance(value, str) and bool(value.strip())
    return type(value) is int and (slot.type == "int" or value > 0)


def rank_templates(context: TaskContext, snapshot: TemplateSnapshot, config: RetrievalConfig) -> RetrievalResult:
    """按意图筛选，只对第一名应用严格阈值。"""
    words = set(re.findall(r"[a-z]+", context.semantic_text.lower()))
    visible_roles = {control.role for control in context.first_screen.controls}
    required = set(context.required_structure)
    ranked = []
    for template in snapshot.templates:
        if template.intent != context.intent:
            continue
        description = set(re.findall(r"[a-z]+", template.description.lower()))
        semantic = Fraction(len(words & description), len(words | description))
        slot = Fraction(sum(_bindable(slot, context) for slot in template.required_slots),
                        len(template.required_slots)) if template.required_slots else Fraction(1)
        capabilities = {*template.capabilities, f"output:{template.output}"}
        structure = Fraction(sum(
            feature in capabilities and
            (feature not in _FIRST_SCREEN_ACTIONS or _FIRST_SCREEN_ACTIONS[feature] in visible_roles)
            for feature in required
        ), len(required))
        total = config.semantic_weight * semantic + config.slot_weight * slot + config.structure_weight * structure
        ranked.append(TemplateScore(template.id, template.version, semantic, slot, structure, total))
    ranked.sort(key=lambda score: (-score.total, score.template_id))
    selected = ranked[0] if ranked else None
    return RetrievalResult(snapshot.version, config.version, config.threshold, tuple(ranked), selected,
                           selected is not None and selected.total > config.threshold)


def draft_from_templates(
    context: TaskContext, snapshot: TemplateSnapshot, config: RetrievalConfig,
) -> TemplateDraftResult:
    """返回实例化原文，让实验运行器在图编码前锁存首稿。"""
    retrieval = rank_templates(context, snapshot, config)
    if context.intent is None:
        return TemplateDraftResult(retrieval, fallback=Fallback(
            "unrecognized_instruction", "/context/first_screen/instruction"))
    if retrieval.selected is None:
        return TemplateDraftResult(retrieval, fallback=Fallback("no_applicable_template"))
    if not retrieval.threshold_passed:
        return TemplateDraftResult(retrieval, fallback=Fallback("below_threshold"))

    template = next(template for template in snapshot.templates if template.id == retrieval.selected.template_id)
    if template.recipe is None:
        return TemplateDraftResult(retrieval, fallback=Fallback(
            "instantiation_failed", "/template/recipe", "No expansion recipe"))
    controls = context.first_screen.controls
    if template.plan_raw is not None:
        for feature in context.required_structure:
            if feature in _FIRST_SCREEN_ACTIONS and sum(c.role == _FIRST_SCREEN_ACTIONS[feature] for c in controls) != 1:
                return TemplateDraftResult(retrieval, fallback=Fallback("instantiation_failed", "/context/first_screen/controls"))
        if template.recipe == "bind_paragraph_word":
            paragraph = next(c.label for c in controls if c.role == "paragraph")
            if context.slots["word_index"] > len(paragraph.split()):
                return TemplateDraftResult(retrieval, fallback=Fallback("instantiation_failed", "/context/slots/word_index"))
        plan = json.loads(template.plan_raw)
        for slot in template.required_slots:
            plan["slots"][slot.name]["value"] = context.slots[slot.name]
    else:
        targets = context.slots.get("targets")
        if not isinstance(targets, tuple):
            return TemplateDraftResult(retrieval, fallback=Fallback(
                "instantiation_failed", "/context/slots/targets", "Expected a list of checkbox labels"))
        if sum(control.role == "submit_button" for control in controls) != 1:
            return TemplateDraftResult(retrieval, fallback=Fallback(
                "instantiation_failed", "/context/first_screen/controls", "Expected one visible submit button"))

        slots: dict[str, JSONValue] = {}
        steps: list[dict[str, JSONValue]] = []
        # 声明的展开规则只给提交增加先后边。同级勾选互相独立。
        for index, target in enumerate(targets):
            matches = sum(control.role == "target_checkbox" and control.label == target for control in controls)
            if matches != 1:
                return TemplateDraftResult(retrieval, fallback=Fallback(
                    "instantiation_failed", f"/context/slots/targets/{index}",
                    f"Expected one visible checkbox for {target!r}, found {matches}",
                ))
            step_id, slot_id = f"check_{index + 1}", f"target_{index + 1}"
            slots[slot_id] = {"role": "checkbox_label", "type": "text", "value": target}
            steps.append({"id": step_id, "action": "check", "role": "target_checkbox",
                          "inputs": {"label": {"slot": slot_id}}})
        steps.append({"id": "submit", "action": "click", "role": "submit_button",
                      "after": [step["id"] for step in steps]})

        plan = {"version": snapshot.dsl_version, "slots": slots, "steps": steps}

    metadata: dict[str, JSONValue] = {
        "template_id": template.id, "template_version": template.version, "snapshot_version": snapshot.version,
        "retrieval_config_version": config.version, "retrieval_score": str(retrieval.selected.total),
        "output_goal": template.output,
    }
    raw = json.dumps(plan, ensure_ascii=False, indent=2)
    return TemplateDraftResult(retrieval, raw=raw, metadata=metadata)


def plan_from_templates(
    context: TaskContext, snapshot: TemplateSnapshot, config: RetrievalConfig,
) -> PlanningResult:
    draft = draft_from_templates(context, snapshot, config)
    if draft.raw is None:
        return PlanningResult(context, draft.retrieval, fallback=draft.fallback)
    candidate = encode_candidate(draft.raw, dsl_version=snapshot.dsl_version, metadata=draft.metadata)
    if candidate.issue is not None:
        return PlanningResult(context, draft.retrieval, fallback=Fallback(
            "instantiation_failed", candidate.issue.path, f"{candidate.issue.code}: {candidate.issue.message}"))
    return PlanningResult(context, draft.retrieval, candidate=candidate)
