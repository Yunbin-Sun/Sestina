"""四项实验的只读模板检索、实例化与首稿输入。"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from decimal import Decimal
from fractions import Fraction
from hashlib import file_digest, sha256
from pathlib import Path
from typing import Literal

from .instantiation_comparison import GUIDANCE, GUIDED, unbound_template
from .miniwob_env import (
    LARGE_CHECKBOX_TASK,
    NATIVE_ACTION_PORTS,
    ActionError,
    PageView,
    catalog_screen,
)
from .miniwob_execute import bind_visible_target
from .native_task_catalog import planner_input, screen_sha256
from .plan_dsl import ACTION_SPECS, PAGE_FIELDS, WORKFLOW_DSL_VERSION, field_path
from .provider import Message
from .template_planning import (
    Fallback,
    TaskContext,
    Template,
    _bindable,
    load_snapshot,
    understand_task,
)

LIBRARY_VERSION = "workflow-library-v2"
CONFIG_VERSION = "template-retrieval-v2"
ROUTE_VERSION = "template-route-v1"
PROMPT_VERSION = "workflow-template-generation-v1"
MODEL_ID = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
MODEL_REVISION = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
MODEL_WEIGHTS_SHA256 = "eaa086f0ffee582aeb45b36e34cdd1fe2d6de2bef61f8a559a1bbc9bd955917b"
FULL = "tgvp"
REMOVE_TEMPLATE = "remove_template"
REMOVE_SLOT_CONSTRAINTS = "remove_slot_constraints"
GenerationArm = Literal["tgvp", "template_guided", "remove_template", "remove_slot_constraints"]

_READ_TABLE_INSTRUCTION = "Enter the value that corresponds with each label into the form and submit when done."
_READ_TABLE_CAPABILITIES = (
    "read:table_row", "input:table_answer_field", "click:submit_button",
    "dependency:table_value_to_matching_field", "output:submit_matching_values",
)
_LEGACY_PUBLIC_ROLES = {
    "find-word": {"paragraph", "answer_field", "submit_button"},
    "use-spinner": {"spinner", "spinner_up", "spinner_down", "submit_button"},
    "login-user": {"username_field", "password_field", "submit_button"},
    "navigate-tree": {"tree", "folder_toggle", "tree_item"},
    "search-engine": {"search_box", "search_button", "result_link", "next_page", "page_number"},
}
_SYSTEM_PROMPT = (
    f'Return one JSON object with version "{WORKFLOW_DSL_VERSION}", slots (an object), and steps (an array). '
    "Use the public instruction, first screen and action table. Slots declare role and type, and can contain value. "
    "Types include text, bool, int, positive_int, nonnegative_int, text_list and page_number_list. "
    "Steps have unique id, action and role, with named inputs and outputs from the public action table. "
    'Use after for required predecessors. Use cases with {"from":"step_id","when":true} for alternative entries. '
    "A case can enter from null or repeat from its own step with repeat:true. Use $from for the case's source. "
    'Expressions can be literals, {"slot":"name"}, {"ref":["step_id","output_name"]}, or {"op":"operator","args":[]}. '
    "An output declares type and, for computed outputs, a value expression. Browser outputs omit value. "
    "Indices start at one. Operators are count, not, contains, and, add, sub, mod, ceil_div, lt, le, gt, ge and eq. "
    f"Page-view output fields are {json.dumps(PAGE_FIELDS, sort_keys=True)}. Return the plan only."
)
_REQUIRE_SLOTS = " Fill every declared slot with the correct value using the public input."
_FALLBACK_EXAMPLE = (
    ' Example for a page with a completed form and a request to submit it: '
    f'{{"version":"{WORKFLOW_DSL_VERSION}","slots":{{}},"steps":'
    '[{"id":"send","action":"click","role":"submit_button"}]}'
)


@dataclass(frozen=True, slots=True)
class LibraryTemplate:
    template: Template
    examples: tuple[str, ...]
    skeleton: str


@dataclass(frozen=True, slots=True)
class TemplateLibrary:
    version: str
    sha256: str
    templates: tuple[LibraryTemplate, ...]


@dataclass(frozen=True, slots=True)
class RetrievalSettings:
    gamma: Fraction
    threshold: Fraction
    sha256: str


@dataclass(frozen=True, slots=True)
class CandidateScore:
    template_id: str
    template_version: str
    semantic: Fraction
    slot: Fraction
    structure: Fraction | None
    base: Fraction
    total: Fraction


@dataclass(frozen=True, slots=True)
class TaskScores:
    intent: str | None
    required_capabilities: tuple[str, ...]
    candidates: tuple[CandidateScore, ...]


@dataclass(frozen=True, slots=True)
class TemplateRoute:
    first_screen_sha256: str
    library: TemplateLibrary
    settings: RetrievalSettings
    scores: TaskScores
    selected: LibraryTemplate | None
    program_raw: str | None
    unbound_program_raw: str | None
    fallback: Fallback | None

    @property
    def skeleton_sha256(self) -> str | None:
        return sha256(self.selected.skeleton.encode()).hexdigest() if self.selected else None

    def record(self, instance_id: str) -> dict:
        """供排程回读。适用标签由评测入口单独关联。"""
        template = self.selected.template if self.selected else None
        return {
            "version": ROUTE_VERSION, "instance_id": instance_id, "first_screen_sha256": self.first_screen_sha256,
            "library_version": self.library.version, "library_sha256": self.library.sha256,
            "config_version": CONFIG_VERSION, "config_sha256": self.settings.sha256, "prompt_version": PROMPT_VERSION,
            "gamma": self.settings.gamma, "threshold": self.settings.threshold, "intent": self.scores.intent,
            "required_capabilities": self.scores.required_capabilities,
            "structure_reason": None if self.scores.required_capabilities else "no_public_required_capabilities",
            "candidates": [asdict(score) | {"rank": rank} for rank, score in enumerate(self.scores.candidates, 1)],
            "selected_template_id": template.id if template else None,
            "selected_template_version": template.version if template else None,
            "skeleton_sha256": self.skeleton_sha256,
            "A": template is not None, "R": self.program_raw is None,
            "first_draft_source": "model_fallback" if self.program_raw is None else "template_rule",
            "fallback": asdict(self.fallback) if self.fallback else None,
        }


@dataclass(frozen=True, slots=True)
class GenerationInput:
    source: Literal["template_rule", "model_fallback", "template_guided"]
    raw: str | None = None
    messages: tuple[Message, ...] = ()
    skeleton_sha256: str | None = None


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def load_library(path: Path) -> TemplateLibrary:
    snapshot = load_snapshot(path)
    if snapshot.version != LIBRARY_VERSION or snapshot.dsl_version != WORKFLOW_DSL_VERSION:
        raise ValueError("四项实验需要新版工作流模板库")
    raw = path.read_bytes()
    templates = []
    for template, record in zip(snapshot.templates, json.loads(raw)["templates"], strict=True):
        examples = record.get("example_queries")
        if not isinstance(examples, list) or any(not isinstance(text, str) or not text.strip() for text in examples):
            raise ValueError(f"模板 {template.id} 的例句须为非空文本列表")
        templates.append(LibraryTemplate(template, tuple(examples), _json(unbound_template(template, snapshot.dsl_version))))
    return TemplateLibrary(snapshot.version, sha256(raw).hexdigest(), tuple(templates))


def config_document(library: TemplateLibrary, gamma: Fraction, threshold: Fraction) -> dict:
    return {"version": CONFIG_VERSION, "library_sha256": library.sha256,
            "model": {"id": MODEL_ID, "revision": MODEL_REVISION, "weights_sha256": MODEL_WEIGHTS_SHA256, "device": "cpu"},
            "gamma": str(gamma), "threshold": str(threshold)}


def load_settings(path: Path, library: TemplateLibrary) -> RetrievalSettings:
    raw = path.read_bytes()
    data = json.loads(raw, parse_float=Decimal)
    identity = config_document(library, Fraction(0), Fraction(0))
    if any(data[key] != identity[key] for key in ("version", "library_sha256", "model")):
        raise ValueError("检索配置的版本、模板库或 MiniLM 权重登记不符")
    gamma, threshold = (Fraction(str(data[key])) for key in ("gamma", "threshold"))
    if not 0 <= gamma < 1 or not 0 <= threshold <= 1:
        raise ValueError("检索配置需满足 0 ≤ gamma < 1 及 0 ≤ threshold ≤ 1")
    return RetrievalSettings(gamma, threshold, sha256(raw).hexdigest())


class MiniLMSemantic:
    """启动时本地加载模型和库文本向量，每次检索用当次的公开原指令。"""

    def __init__(self, model_dir: Path, library: TemplateLibrary):
        with (model_dir / "model.safetensors").open("rb") as weights:
            if file_digest(weights, "sha256").hexdigest() != MODEL_WEIGHTS_SHA256:
                raise ValueError("MiniLM 权重摘要与登记版本不符")
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(str(model_dir.resolve()), device="cpu", local_files_only=True,
                                         model_kwargs={"use_safetensors": True})
        texts = tuple(dict.fromkeys(text for entry in library.templates
                                    for text in (entry.template.description, *entry.examples)))
        self.embeddings = dict(zip(texts, self._embeddings(texts), strict=True)) if texts else {}

    def _embeddings(self, texts: tuple[str, ...]):
        from numpy.linalg import norm

        vectors = self.model.encode(list(texts), convert_to_numpy=True).astype("float64")
        lengths = norm(vectors, axis=1, keepdims=True)
        lengths[lengths == 0] = 1
        return vectors / lengths

    def __call__(self, instruction: str, candidates: tuple[LibraryTemplate, ...]) -> tuple[Fraction, ...]:
        query, = self._embeddings((instruction,))
        scores = []
        for entry in candidates:
            best = max(float(query @ self.embeddings[text]) for text in (entry.template.description, *entry.examples))
            scores.append(Fraction(str(min(1.0, max(0.0, best)))))
        return tuple(scores)


SemanticScorer = Callable[[str, tuple[LibraryTemplate, ...]], tuple[Fraction, ...]]


def score_candidates(context: TaskContext, library: TemplateLibrary, semantic: SemanticScorer) -> TaskScores:
    intent, required = context.intent, context.required_structure
    if (context.instruction == _READ_TABLE_INSTRUCTION
            and {"table_row", "table_answer_field"} <= {control.role for control in context.first_screen.controls}):
        intent, required = "read_and_submit", _READ_TABLE_CAPABILITIES
    elif intent == "find_word":
        intent = "read_and_submit"

    candidates = tuple(entry for entry in library.templates
                       if ("read_and_submit" if entry.template.intent == "find_word" else entry.template.intent) == intent)
    if not candidates:
        return TaskScores(intent, required, ())

    needed = set(required)
    scores = []
    for entry, semantics in zip(candidates, semantic(context.instruction, candidates), strict=True):
        template = entry.template
        slots = template.required_slots
        # 明确的空目标集可实例化，槽位分仍按协议只计非空值。
        slot = Fraction(sum(_bindable(item, context) and context.slots[item.name] != () for item in slots),
                        len(slots)) if slots else Fraction(1)
        supported = {*template.capabilities, f"output:{template.output}"}
        structure = Fraction(len(needed & supported), len(needed)) if needed else None
        base = Fraction(3, 5) * semantics + Fraction(2, 5) * slot
        scores.append(CandidateScore(template.id, template.version, semantics, slot, structure, base, base))
    return TaskScores(intent, required, tuple(scores))


def rank_candidates(scores: TaskScores, gamma: Fraction) -> TaskScores:
    ranked = [replace(row, total=row.base if row.structure is None else (1 - gamma) * row.base + gamma * row.structure)
              for row in scores.candidates]
    return replace(scores, candidates=tuple(sorted(ranked, key=lambda row: (-row.total, row.template_id))))


def accepted_candidate(scores: TaskScores, threshold: Fraction) -> CandidateScore | None:
    return scores.candidates[0] if scores.candidates and scores.candidates[0].total >= threshold else None


def _instantiate(entry: LibraryTemplate, context: TaskContext) -> tuple[str | None, str | None, Fallback | None]:
    plan = json.loads(entry.skeleton)
    page = context.first_screen
    for slot in entry.template.required_slots:
        if not _bindable(slot, context):
            return None, None, Fallback("instantiation_failed", field_path("/context/slots", slot.name),
                                        f"Expected a bindable {slot.type} value")

    if "for_each" in plan:
        directive = plan["for_each"]
        targets = context.slots[directive["in"]["parameter"]]
        slot_shape = directive["slot"]
        step_shape = directive["step"]
        slots, steps, values = {}, [], {}
        for index, target in enumerate(targets, directive["index_base"]):
            try:
                bind_visible_target(step_shape["role"], {"label": target}, page)
            except ActionError as error:
                return None, None, Fallback("instantiation_failed", f"/context/slots/targets/{index - 1}", str(error))
            slot_id = slot_shape["name"].format(index=index)
            slots[slot_id] = {"role": slot_shape["role"], "type": slot_shape["type"]}
            values[slot_id] = target
            step = step_shape | {"id": step_shape["id"].format(index=index), "inputs": {
                name: {"slot": expr["slot"].format(index=index)} for name, expr in step_shape["inputs"].items()
            }}
            steps.append(step)
        tail = [step | {"after": [created["id"] for created in steps]} for step in plan["steps"]]
        plan = {"version": plan["version"], "slots": slots, "steps": steps + tail}
        initial_roles = tuple(dict.fromkeys(step["role"] for step in tail))
    else:
        values = {slot.name: context.slots[slot.name] for slot in entry.template.required_slots}
        initial_roles = tuple(dict.fromkeys(step["role"] for step in plan["steps"]))

    try:
        controls = {role: bind_visible_target(role, {}, page) for role in initial_roles}
    except ActionError as error:
        return None, None, Fallback("instantiation_failed", "/context/first_screen/controls", str(error))
    if "paragraph" in controls and values["word_index"] > len(controls["paragraph"].label.split()):
        return None, None, Fallback("instantiation_failed", "/context/slots/word_index", "Word index outside paragraph")

    unbound = _json(plan)
    for name, value in values.items():
        plan["slots"][name]["value"] = value
    return _json(plan), unbound, None


def prepare_template_route(task: str, page: PageView, library: TemplateLibrary, settings: RetrievalSettings,
                           semantic: SemanticScorer) -> TemplateRoute:
    context = understand_task(page)
    scores = rank_candidates(score_candidates(context, library, semantic), settings.gamma)
    selected = program_raw = unbound = None
    candidate = accepted_candidate(scores, settings.threshold)
    if candidate is not None:
        selected = next(entry for entry in library.templates if entry.template.id == candidate.template_id)
        program_raw, unbound, fallback = _instantiate(selected, context)
    elif scores.candidates:
        fallback = Fallback("below_threshold")
    elif scores.intent is None:
        fallback = Fallback("unrecognized_instruction", "/context/first_screen/instruction")
    else:
        fallback = Fallback("no_applicable_template")
    return TemplateRoute(screen_sha256(catalog_screen(task, page)), library, settings, scores, selected,
                         program_raw, unbound, fallback)


def build_generation_input(task: str, page: PageView, arm: GenerationArm,
                           route: TemplateRoute | None = None) -> GenerationInput:
    """从同一首屏及选中骨架构造首稿输入，回包由调用者原样锁存。"""
    screen = catalog_screen(task, page)
    if arm == REMOVE_TEMPLATE:
        route = None
    elif arm in (FULL, GUIDED, REMOVE_SLOT_CONSTRAINTS):
        if route is None or route.first_screen_sha256 != screen_sha256(screen):
            raise ValueError("该生成臂需要与同一公开首屏对应的路由")
    else:
        raise ValueError(f"未知模板生成臂：{arm}")

    enforce_slots = arm != REMOVE_SLOT_CONSTRAINTS
    if arm in (FULL, REMOVE_SLOT_CONSTRAINTS) and route.program_raw is not None:
        raw = route.program_raw if enforce_slots else route.unbound_program_raw
        return GenerationInput("template_rule", raw=raw, skeleton_sha256=route.skeleton_sha256)

    if arm == GUIDED and route.selected is None:
        raise ValueError("同模板模型臂仅用于接纳模板的起点")

    # 01 已登记的题使用原公共动作字典。两种复选框页共享同一动作能力。
    public_task = LARGE_CHECKBOX_TASK if task == "click-checkboxes" else task
    if public_task in NATIVE_ACTION_PORTS:
        public = planner_input(public_task, screen)
    else:
        roles = _LEGACY_PUBLIC_ROLES[task]
        actions = [dict(action=action, role=role, **asdict(spec)) for (action, role), spec in ACTION_SPECS.items()
                   if role in roles]
        public = {"instruction": screen["instruction"], "first_screen": screen["content"], "actions": actions}
    system = _SYSTEM_PROMPT + (_REQUIRE_SLOTS if enforce_slots else "")
    if arm == GUIDED:
        messages = (Message("system", system), Message("user", _json(public)),
                    Message("user", _json({"instruction": GUIDANCE, "template": json.loads(route.selected.skeleton)})))
        return GenerationInput("template_guided", messages=messages, skeleton_sha256=route.skeleton_sha256)
    return GenerationInput("model_fallback", messages=(Message("system", system + _FALLBACK_EXAMPLE),
                                                       Message("user", _json(public))),
                           skeleton_sha256=route.skeleton_sha256 if route else None)
