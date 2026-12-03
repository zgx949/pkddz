"""F2/F3：只读真实 BotDriver 事件，以公开 T25 编译生成竞争前缀。"""

import asyncio
import json
from pathlib import Path

from prepare import OfflineSpeech, presentations
from pydantic import TypeAdapter

from pkddz.engine import Event
from pkddz.show import Overrides, apply_overrides, compile_timeline

SOURCE = Path(__file__).parents[2] / "tests/director/fixtures/bot-replay.json"
OUTPUT = Path(__file__).parents[2] / "tests/director/fixtures/public-prefixes-more.json"


async def prefix(events: tuple[Event, ...]) -> dict[str, object]:
    """同一真实事件前缀同时产生基础与思考覆盖后的完整快照。"""
    seats = presentations()
    provider = OfflineSpeech()
    document = Overrides.model_validate(
        {
            "base_rev": 1,
            "edits": [{"op": "set_think_ms", "event_seq": 2, "duration_ms": 1500}],
        }
    )
    base = await compile_timeline(events, seats, provider)
    saved = await apply_overrides(events, seats, provider, document)
    return {
        "base": base.model_dump(mode="json"),
        "saved": saved.model_dump(mode="json"),
    }


async def generate() -> dict[str, object]:
    """所有动作仍来自已记录的真实完整对局，不手写竞争事件。"""
    source = SOURCE.read_bytes()
    raw = json.loads(source)
    adapter = TypeAdapter(Event)
    events = tuple(adapter.validate_python(event) for event in raw["events"])
    result = {}
    for length in (3, 5, 6, 8):
        result[str(length)] = await prefix(events[:length])
    if SOURCE.read_bytes() != source:
        raise ValueError("只读源事件发生变化")
    return result


if __name__ == "__main__":
    OUTPUT.write_text(json.dumps(asyncio.run(generate()), sort_keys=True) + "\n")
