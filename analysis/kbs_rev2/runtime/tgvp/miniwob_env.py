"""本地 MiniWoB++ 会话和公开页面。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .plan_dsl import ACTION_SPECS, ActionSpec

if TYPE_CHECKING:

    pass


LARGE_CHECKBOX_TASK = "click-checkboxes-large"
SOFT_CHECKBOX_TASK = "click-checkboxes-soft"
TABLE_TASK = "read-table-2"
SPINNER_TASK = "use-spinner"
SEARCH_TASK = "search-engine"
CHECKBOX_TASKS = ("click-checkboxes", LARGE_CHECKBOX_TASK, SOFT_CHECKBOX_TASK)
TASKS = ("click-checkboxes", "search-engine", "login-user", "navigate-tree", "use-spinner", "find-word",
         LARGE_CHECKBOX_TASK, TABLE_TASK, SOFT_CHECKBOX_TASK)
TEXT_FIELDS = {"search_box", "username_field", "password_field", "answer_field", "table_answer_field"}

CHECKBOX_ACTION_PORTS = {key: ACTION_SPECS[key] for key in (
    ("check", "target_checkbox"), ("click", "submit_button"),
)}
NATIVE_ACTION_PORTS = {
    LARGE_CHECKBOX_TASK: CHECKBOX_ACTION_PORTS,
    SOFT_CHECKBOX_TASK: CHECKBOX_ACTION_PORTS,
    SPINNER_TASK: {key: ACTION_SPECS[key] for key in (
        ("read", "spinner"), ("click", "spinner_up"), ("click", "spinner_down"), ("click", "submit_button"),
    )},
    SEARCH_TASK: {key: ACTION_SPECS[key] for key in (
        ("input", "search_box"), ("click", "search_button"), ("click", "page_number"),
        ("click", "next_page"), ("click", "result_link"),
    )},
    TABLE_TASK: {
        ("read", "table_row"): ActionSpec({"label": "text"}, {"value": "text"}),
        ("input", "table_answer_field"): ActionSpec({"label": "text", "text": "text"}, {}),
        ("click", "submit_button"): ACTION_SPECS["click", "submit_button"],
    },
}


class EnvironmentError(RuntimeError):
    """本地浏览器未返回有效的环境结果。"""


class ActionError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class Control:
    ref: int
    role: str
    label: str
    value: str | bool | None = None


@dataclass(frozen=True, slots=True)
class PointerControl(Control):
    center: tuple[int, int] = (0, 0)


@dataclass(frozen=True, slots=True)
class TreeItem(Control):
    path: tuple[int, ...] = ()
    kind: str = ""
    toggle: str | None = None


@dataclass(frozen=True, slots=True)
class PageView:
    sequence: int
    instruction: str
    controls: tuple[Control, ...]

    @property
    def results(self) -> tuple[Control, ...]:
        return tuple(control for control in self.controls if control.role == "result_link")

    @property
    def page_numbers(self) -> tuple[int, ...]:
        return tuple(int(control.label) for control in self.controls if control.role == "page_number")

    @property
    def has_next(self) -> bool:
        return any(control.role == "next_page" for control in self.controls)

    @property
    def spinner_value(self) -> int:
        for control in self.controls:
            if control.role == "spinner":
                return int(control.value)
        raise ActionError("missing_target", "No visible spinner value")

    @property
    def tree_labels(self) -> tuple[str, ...]:
        return tuple(c.label for c in self.controls if c.role == "tree_item")


def catalog_screen(task: str, page: PageView) -> dict:
    """按登记的公开内容核对起点，浏览器临时 ref 不参与跨会话比较。"""
    by_role = {c.role: c for c in page.controls}
    button = by_role["submit_button"].label if "submit_button" in by_role else None
    if task in CHECKBOX_TASKS:
        content = {"boxes": [{"label": c.label, "checked": c.value} for c in page.controls
                             if c.role == "target_checkbox"], "button": button}
    elif task == "search-engine":
        content = {"search_value": by_role["search_box"].value, "button": by_role["search_button"].label,
                   "results": [c.label for c in page.results]}
    elif task == "login-user":
        content = {"fields": [[c.label, c.value] for c in page.controls
                              if c.role in ("username_field", "password_field")], "button": button}
    elif task == "navigate-tree":
        content = {"visible_nodes": [{"path": list(c.path), "label": c.label, "kind": c.kind, "toggle": c.toggle}
                                     for c in page.controls if isinstance(c, TreeItem)]}
    elif task == "use-spinner":
        content = {"value": page.spinner_value, "controls": [c.role.removeprefix("spinner_") for c in page.controls
                                                             if c.role in ("spinner_up", "spinner_down")], "button": button}
    elif task == TABLE_TASK:
        content = {
            "rows": [{"label": c.label, "value": c.value} for c in page.controls if c.role == "table_row"],
            "fields": [{"label": c.label, "value": c.value} for c in page.controls if c.role == "table_answer_field"],
            "button": button,
        }
    elif task == "find-word":
        content = {"paragraph": by_role["paragraph"].label, "answer": by_role["answer_field"].value, "button": button}
    else:
        raise ValueError(f"Unsupported MiniWoB++ task: {task}")
    return {"instruction": page.instruction, "content": content}


@dataclass(frozen=True, slots=True)
class NativeClock:
    start_ms: int
    limit_ms: int


@dataclass(frozen=True, slots=True)
class NativeTerminal:
    terminated: bool
    truncated: bool
    reason: str | None
    raw_reward: float
    env_reward: float
    complete_success: bool
    partial_credit: bool
    observed_at_ms: int


@dataclass(frozen=True, slots=True)
class ActionTransition:
    page: PageView | None
    terminal: NativeTerminal | None
    dispatched: bool
    observed_at_ms: int


@dataclass(frozen=True, slots=True)
class ReadTransition(ActionTransition):
    value: str | None



class MiniWoBSession:
    """Session interface for external executors. No browser transport is bundled."""
    def __init__(self, *args, **kwargs):
        raise RuntimeError("Use an injected session for offline replay")
