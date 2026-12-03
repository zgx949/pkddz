"""只读导出真实事件及 T09 投影 Schema，供 web 的确定性类型生成使用。"""

import json
import re
import sys
from pathlib import Path
from typing import get_args, get_type_hints

from backend_samples import backend_samples
from pydantic import JsonValue, TypeAdapter
from showmatch_contracts import showmatch_contracts
from showmatch_samples import showmatch_samples

from pkddz.engine import Event, build_referee_view
from pkddz.server.roles.seat_roles import public_options

ROOT = Path(__file__).resolve().parents[2]
OVERLAY_EXAMPLE_COUNT = 2


def _overlay_examples() -> list[object]:
    document = (ROOT / "docs/reference/interfaces.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```json\n(.*?)\n```", document, flags=re.DOTALL)
    selected = [block for block in blocks if '"g_overlay_' in block]
    if len(selected) != OVERLAY_EXAMPLE_COUNT:
        raise ValueError("05 必须保留完整与零时长两个 Q017 overlay 示例")
    return [json.loads(block) for block in selected]


def export_contracts() -> dict[str, object]:
    """返回真实 JSON Schema、后端序列化 JSON 及批准文档的完整示例。"""
    referee_type = get_type_hints(build_referee_view)["return"]
    return {
        "event": TypeAdapter(Event).json_schema(),
        "referee": TypeAdapter(referee_type).json_schema(),
        "referee_json_value_fields": _json_value_fields(referee_type),
        "samples": backend_samples(),
        "overlay_examples": _overlay_examples(),
        "showmatch": showmatch_contracts(),
        "showmatch_samples": showmatch_samples(),
        "role_options": public_options(),
    }


def _has_json_value(annotation: object) -> bool:
    if annotation is JsonValue:
        return True
    return any(_has_json_value(argument) for argument in get_args(annotation))


def _json_value_fields(referee_type: type[object]) -> list[str]:
    annotations = get_type_hints(referee_type)
    return sorted(name for name, item in annotations.items() if _has_json_value(item))


if __name__ == "__main__":
    sys.stdout.write(
        json.dumps(export_contracts(), ensure_ascii=False, sort_keys=True) + "\n"
    )
