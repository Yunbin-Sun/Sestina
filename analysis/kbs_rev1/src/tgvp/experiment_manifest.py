import json
from pathlib import Path
from hashlib import sha256
from decimal import Decimal
from fractions import Fraction
from dataclasses import asdict, is_dataclass

ROOT = Path(__file__).resolve().parents[2]


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def json_value(value):
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, (Decimal, Fraction)):
        return str(value)
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def write_json(path: Path, value: object) -> None:
    # 独立事件只有在完整写入后才对回读者可见。
    temp = path.with_suffix(".tmp")
    temp.write_text(
        json.dumps(
            value, ensure_ascii=False, default=json_value, allow_nan=False, indent=2
        )
        + "\n",
        encoding="utf-8",
    )
    temp.replace(path)


def digest(value: object) -> str:
    return sha256(
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode()
    ).hexdigest()
