"""T30 离线样本：仅用公开 BotDriver / T25 入口，不修改 Python 源码。"""

import asyncio
import hashlib
import json
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from pkddz.agents.bots import BotClock, BotDriver, Decision, greedy_bot
from pkddz.core import RulesConfig
from pkddz.engine import Dealt, Event, GameCreated, GameStatus, Seat
from pkddz.show import (
    Overrides,
    SeatPresentation,
    apply_overrides,
    compile_timeline,
)
from pkddz.store import GameRecord, append_events, create_game, open_database
from pkddz.tournament import create_dealset
from pkddz.tts import SpeechAudio

OUTPUT = Path(__file__).parents[2] / "tests/director/fixtures/bot-replay.json"
GAME_ID = "t30_bot_public"
STAMP = "2026-11-28T00:00:00Z"
DELAY_MS = 420
SPEECH_MS = 200
ENVELOPE_SAMPLES = 10


@dataclass
class LogicalClock:
    """可信逻辑比赛时钟，不进行真实等待。"""

    value: int = 0

    def now(self) -> int:
        """读取逻辑时间。"""
        return self.value

    def utc(self) -> str:
        """读取固定 UTC。"""
        return STAMP

    def wait(self, milliseconds: int) -> None:
        """推进注入比赛时钟。"""
        self.value += milliseconds


class OfflineSpeech:
    """注入确定性静音媒体元数据，不调用云或本机语音合成。"""

    async def synthesize(self, text: str, voice_id: str) -> SpeechAudio:
        """给真实 T25 提供确定性时长，浏览器仅核对音频状态。"""
        digest = hashlib.sha256(f"{text}:{voice_id}".encode()).hexdigest()
        return SpeechAudio(
            Path(f"/offline/{digest}.wav"),
            SPEECH_MS,
            (0.0,) * ENVELOPE_SAMPLES,
        )


def initial_events() -> tuple[GameCreated, Dealt]:
    """通过真实公开牌组与事件模型建局。"""
    deal = create_dealset("t30-director-public-bot", 1).deals[0]
    header = {"game_id": GAME_ID, "ts": STAMP, "game_clock_ms": 0}
    created = GameCreated.model_validate(
        {
            **header,
            "seq": 0,
            "type": "GameCreated",
            "payload": {
                "deal_id": "t30-deal",
                "dealset_id": "t30-set",
                "perm_idx": 0,
                "seat_map": {"0": "bot0", "1": "bot1", "2": "bot2"},
                "rules_version": "v1",
                "prompt_version": "v1",
                "rules_config": asdict(RulesConfig()),
            },
        }
    )
    hands = (tuple(sorted((*deal.hands[0], *deal.bottom))), *deal.hands[1:])
    dealt = Dealt.model_validate(
        {
            **header,
            "seq": 1,
            "type": "Dealt",
            "payload": {"hands": hands, "bottom": deal.bottom, "landlord_seat": 0},
        }
    )
    return created, dealt


async def bot_events(path: Path) -> tuple[Event, ...]:
    """真实 SQLite、BotDriver、GameEngine 完成一整局。"""
    clock = LogicalClock()
    with closing(open_database(path)) as connection:
        create_game(
            connection,
            GameRecord(
                id=GAME_ID,
                track_id="t30",
                deal_id="t30-deal",
                perm_idx=0,
                seat_map={"0": "bot0", "1": "bot1", "2": "bot2"},
            ),
        )
        append_events(
            connection, GAME_ID, [e.model_dump(mode="json") for e in initial_events()]
        )
        driver = BotDriver(
            connection, GAME_ID, BotClock(clock.now, clock.utc, clock.wait)
        )
        await driver.engine.start()
        while driver.engine.state.status == GameStatus.PLAYING:
            choice = greedy_bot(driver.moves())
            await driver.submit(
                Decision(choice.text, DELAY_MS),
                f"t30-{len(driver.engine.state.events)}",
            )
        return driver.engine.state.events


def presentations() -> tuple[SeatPresentation, ...]:
    """显式设置与 GameCreated 一致的三个公开演出座位。"""
    return tuple(
        SeatPresentation(
            seat=Seat(index),
            agent_id=f"bot{index}",
            display_name=f"Bot {index}",
            character=f"offline_{index}",
            voice="offline",
        )
        for index in range(3)
    )


def edits(events: tuple[Event, ...]) -> list[dict[str, object]]:
    """冻结六编辑样本，目标来自本次真实事件。"""
    action = next(e.seq for e in events if e.type == "ActionPlayed")
    turn = next(e.seq for e in events if e.type == "TurnStarted")
    return [
        {"op": "set_camera", "event_seq": action, "preset": "top"},
        {"op": "set_taunt", "event_seq": action, "text": "精彩一手"},
        {"op": "set_think_ms", "event_seq": turn, "duration_ms": 1500},
        {"op": "slowmo", "event_seq": action, "rate": 0.5},
        {"op": "insert_pause", "event_seq": action, "after": True, "duration_ms": 1500},
        {"op": "add_marker", "event_seq": action, "label": "精彩一手"},
    ]


async def prepare(path: Path) -> dict[str, object]:
    """编译基础、单项六编辑及合并输出，记录事件原始字节哈希。"""
    events = await bot_events(path)
    raw = "\n".join(event.model_dump_json() for event in events)
    document = {"base_rev": 1, "edits": edits(events)}
    provider = OfflineSpeech()
    seats = presentations()
    base = await compile_timeline(events, seats, provider)
    combined = await apply_overrides(
        events, seats, provider, Overrides.model_validate(document)
    )
    singles = {}
    for edit in document["edits"]:
        changed = Overrides.model_validate({"base_rev": 1, "edits": [edit]})
        rendered = await apply_overrides(events, seats, provider, changed)
        singles[str(edit["op"])] = rendered.model_dump(mode="json")
    if raw != "\n".join(event.model_dump_json() for event in events):
        raise ValueError("公开编译修改了事件")
    return {
        "source": (
            "real BotDriver SQLite game + public compile_timeline/apply_overrides; "
            "injected offline speech metadata"
        ),
        "events": [event.model_dump(mode="json") for event in events],
        "event_jsonl": raw,
        "event_sha256": hashlib.sha256(raw.encode()).hexdigest(),
        "timeline": base.model_dump(mode="json"),
        "combined": combined.model_dump(mode="json"),
        "overrides": document,
        "singles": singles,
    }


if __name__ == "__main__":
    with TemporaryDirectory(prefix="t30-fixture-") as directory:
        result = asyncio.run(prepare(Path(directory) / "bot.sqlite"))
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, sort_keys=True) + "\n")
