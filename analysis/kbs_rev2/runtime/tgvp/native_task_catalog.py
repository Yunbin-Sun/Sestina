import json
from dataclasses import asdict
from hashlib import sha256
from .miniwob_env import NATIVE_ACTION_PORTS


def screen_sha256(screen: dict) -> str:
    # 沿用六族筛选材料的序列化方式，使历史首屏摘要可直接参与排除。
    return sha256(
        json.dumps(
            screen, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def action_ports(task: str) -> list[dict]:
    return [
        dict(action=action, role=role, **asdict(spec))
        for (action, role), spec in NATIVE_ACTION_PORTS[task].items()
    ]


def planner_input(task: str, screen: dict) -> dict:
    """从公开页面构建各方法共用的输入。"""
    return {
        "instruction": screen["instruction"],
        "first_screen": screen["content"],
        "actions": action_ports(task),
    }
