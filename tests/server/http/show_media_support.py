"""阶段 2A 专用真实 SQLite/PCM 文件装配，不替代公开 show 编译器。"""

import hashlib
import json
import sqlite3
import wave
from contextlib import closing
from dataclasses import dataclass

from tests.server.director.referee_support import TOKEN, event, initial_events, snapshot

from pkddz.engine import GameState, Seat
from pkddz.server import (
    LocalResources,
    MediaRegistry,
    RefereeAuth,
    RefereeResources,
    ServerConfig,
    ShowTimelineSource,
)
from pkddz.show import SeatPresentation
from pkddz.store import GameRecord, append_events, create_game, open_database
from pkddz.tts import SpeechAudio


def write_audio(directory, key):
    path = directory / f"{key}.wav"
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(8000)
        stream.writeframes(b"\x00\x10\x00\xf0" * 320)
    audio = SpeechAudio(path, 80, (0.125,) * 4)
    audio.envelope_path.write_text(json.dumps(audio.envelope))
    return audio


class LocalProvider:
    """按文本/配置哈希生成真实 PCM 与 JSON，完全本地且可控失败。"""

    def __init__(self, directory):
        """绑定本测试目录及可观察调用列表。"""
        self.directory = directory
        self.calls = []
        self.failure = None
        self.fail_text = None
        self.observe = None

    async def synthesize(self, text, voice_id):
        """写真实可解码文件；允许测试注入错误或验证连接已关闭。"""
        self.calls.append((text, voice_id))
        if self.observe is not None:
            self.observe()
        if self.failure is not None and text == self.fail_text:
            raise self.failure
        key = hashlib.sha256(
            json.dumps((text, "deterministic-pcm-v1", voice_id)).encode()
        ).hexdigest()
        return write_audio(self.directory, key)


def presentations(state: GameState):
    return tuple(
        SeatPresentation(
            seat=Seat(index),
            agent_id=state.created.payload.seat_map[str(index)],
            display_name=agent,
            character="offline",
            voice=agent,
        )
        for index, agent in enumerate(("a", "b", "c"))
    )


def played(seq, seat=0):
    move = {"kind": "single", "main_rank": 0, "length": 1, "text": "3"}
    cards = [0]
    if seat != 0:
        move = {"kind": "pass", "main_rank": -1, "length": 1, "text": "PASS"}
        cards = []
    return event(
        "ActionPlayed",
        {
            "turn_id": seat + 1,
            "seat": seat,
            "request_id": f"r{seat}",
            "move": move,
            "card_ids": cards,
            "taunt": f"original-{seat}",
            "emotion": "smug",
            "reason": None,
        },
        seq,
    )


def next_turn(seq, seat=1):
    payload = initial_events()[2].payload.model_dump(mode="json")
    payload.update(
        turn_id=seat + 1,
        seat=seat,
        lead=False,
        prev_move={"kind": "single", "main_rank": 0, "length": 1, "text": "3"},
        prev_seat=0,
    )
    return event("TurnStarted", payload, seq)


@dataclass(frozen=True)
class ShowHarness:
    """本测试拥有的显式生产依赖与可控本地提供方。"""

    config: ServerConfig
    source: ShowTimelineSource
    provider: LocalProvider
    registry: MediaRegistry


def show_harness(tmp_path):
    audio = tmp_path / "audio"
    overrides = tmp_path / "overrides"
    audio.mkdir()
    overrides.mkdir()
    database = tmp_path / "facts.sqlite"
    with closing(open_database(database)) as connection:
        create_game(
            connection,
            GameRecord(
                id="g_test",
                track_id="track",
                deal_id="deal",
                perm_idx=0,
                seat_map={"0": "a", "1": "b", "2": "c"},
            ),
        )
        facts = [*initial_events(), played(3), next_turn(4)]
        append_events(
            connection, "g_test", [item.model_dump(mode="json") for item in facts]
        )
    registry = MediaRegistry(audio)
    provider = LocalProvider(audio)
    source = ShowTimelineSource(database, presentations, provider, registry)
    local = LocalResources(overrides, audio, media_registry=registry)
    resources = RefereeResources(database, (), snapshot, timeline=source)
    return ShowHarness(
        ServerConfig(RefereeAuth(TOKEN), resources, local), source, provider, registry
    )


def raw_events(database):
    with closing(
        sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)
    ) as connection:
        connection.text_factory = bytes
        return connection.execute(
            "SELECT * FROM events ORDER BY game_id, seq"
        ).fetchall()


def append_fact(database, fact):
    with closing(open_database(database)) as connection:
        append_events(connection, "g_test", [fact.model_dump(mode="json")])


def override(base_rev, text="edited"):
    return {
        "base_rev": base_rev,
        "edits": [{"op": "set_taunt", "event_seq": 3, "text": text}],
    }


def media_payload(timeline):
    return next(
        clip["payload"] for clip in timeline["clips"] if clip["track"] == "audio:0"
    )
