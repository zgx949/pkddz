"""T24 本机客户端夹具；SQLite/fold/覆盖/媒体均使用真实临时资源。"""

import asyncio
import json
import secrets
from contextlib import closing
from dataclasses import asdict, dataclass

from pydantic import TypeAdapter

from pkddz.core import RulesConfig
from pkddz.engine import (
    Budget,
    Event,
    GameStatus,
    apply,
    fold,
)
from pkddz.server.app import ServerConfig
from pkddz.server.director.referee_models import (
    LocalResources,
    RefereeAuth,
    RefereeError,
    RefereeResources,
    RefereeSnapshot,
    Track,
)
from pkddz.store import (
    GameCache,
    GameRecord,
    append_events,
    create_game,
    open_database,
    read_events,
    transaction,
    update_game_cache,
)

TOKEN = secrets.token_urlsafe(32)
PLAYER = "synthetic-player-credential"
SECRET = secrets.token_urlsafe(32)
AUTH = {"Authorization": f"Bearer {TOKEN}"}
AUDIO_KEY = "a" * 64
EVENT = TypeAdapter(Event)
_BUDGET = Budget(time_left_ms=95000, queries_left=7, submits_left=1)


def event(kind, payload, seq):
    return EVENT.validate_python(
        {
            "game_id": "g_test",
            "seq": seq,
            "type": kind,
            "ts": "2026-11-28T00:00:00Z",
            "game_clock_ms": 0,
            "payload": payload,
        }
    )


def initial_events():
    return [
        event(
            "GameCreated",
            {
                "deal_id": "deal",
                "dealset_id": "dealset",
                "perm_idx": 0,
                "seat_map": {"0": "a", "1": "b", "2": "c"},
                "rules_version": "r1",
                "rules_config": asdict(RulesConfig()),
                "prompt_version": "p1",
            },
            0,
        ),
        event(
            "Dealt",
            {
                "hands": [list(range(20)), list(range(20, 37)), list(range(37, 54))],
                "bottom": [17, 18, 19],
                "landlord_seat": 0,
            },
            1,
        ),
        event(
            "TurnStarted",
            {
                "turn_id": 1,
                "seat": 0,
                "lead": True,
                "prev_move": None,
                "prev_seat": None,
                "deadline_ms": 120000,
                "budget": _BUDGET.model_dump(),
            },
            2,
        ),
    ]


def snapshot(state):
    budget = None
    if state.turn is not None:
        budget = _BUDGET
    return RefereeSnapshot(
        budget,
        {
            "a": {
                "model_id": "offline",
                "api_key": SECRET,
                "params": {"value": SECRET, "nested": TOKEN},
            },
        },
    )


class TimelineFixture:
    """仅测试 T24 注入/持久化边界的协议替身，不宣称 T25 编译验收。"""

    def __init__(self):
        """记录边界调用及可控资源失败。"""
        self.failure = None
        self.calls = []

    async def read(self, game_id, overrides):
        """提供仅用于测试依赖注入的固定时间轴响应。"""
        self.calls.append(overrides)
        if self.failure is not None:
            raise RefereeError(self.failure, "Timeline unavailable")
        revision = 1
        if overrides is not None:
            revision = overrides.base_rev + 1
        return {
            "game_id": game_id,
            "rev": revision,
            "duration_ms": 0,
            "seats": [_presentation(seat) for seat in range(3)],
            "clips": [
                {
                    "id": "e0:overlay",
                    "event_seq": 0,
                    "track": "overlay",
                    "start_ms": 0,
                    "duration_ms": 0,
                    "payload": {
                        "status": "CREATED",
                        "landlord_seat": 0,
                        "turn_id": None,
                        "seat": None,
                        "hands": {"0": "", "1": "", "2": ""},
                        "cards_left": {"0": 0, "1": 0, "2": 0},
                        "last_move": None,
                        "scores": [0, 0, 0],
                    },
                }
            ],
            "markers": [],
        }


def _presentation(seat):
    return {
        "seat": seat,
        "agent_id": str(seat),
        "display_name": str(seat),
        "character": "local",
        "voice": "offline",
    }


class ControlFixture:
    """可信控制测试适配器：用真实 apply/事务验证暂停恢复与事件推送。"""

    def __init__(self, database):
        """绑定临时 SQLite 与控制操作锁。"""
        self.database = database
        self.lock = asyncio.Lock()

    async def __call__(self, game_id, action):
        """在真实事务中暂停或恢复。"""
        async with self.lock:
            return self._persist(game_id, action)

    def _persist(self, game_id, action):
        with (
            closing(open_database(self.database)) as connection,
            transaction(connection),
        ):
            state = fold(
                [EVENT.validate_python(raw) for raw in read_events(connection, game_id)]
            )
            change = self._change(state, action)
            if change is None:
                return state
            updated = apply(state, change)
            append_events(connection, game_id, [change.model_dump(mode="json")])
            update_game_cache(
                connection, game_id, GameCache(status=updated.status.value)
            )
            return updated

    def _change(self, state, action):
        if state.turn is None:
            raise RefereeError(409, "No open turn")
        if action == "suspend" and state.status == GameStatus.SUSPENDED:
            return None
        if action == "resume" and state.status == GameStatus.PLAYING:
            return None
        payload = {"turn_id": state.turn.payload.turn_id}
        kind = "TurnResumed"
        if action == "suspend":
            kind = "TurnSuspended"
            payload.update(cause="manual", detail="")
        return event(kind, payload, len(state.events))


@dataclass(frozen=True)
class Harness:
    """临时持久化输入及注入源。"""

    config: ServerConfig
    timeline: TimelineFixture


def harness(tmp_path):
    database = tmp_path / "games.sqlite"
    local = LocalResources(
        tmp_path / "overrides", tmp_path / "audio", frozenset((AUDIO_KEY,))
    )
    local.overrides.mkdir()
    local.audio.mkdir()
    (local.audio / f"{AUDIO_KEY}.wav").write_bytes(b"RIFF-local-test-WAVE")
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
        append_events(
            connection,
            "g_test",
            [item.model_dump(mode="json") for item in initial_events()],
        )
    timeline = TimelineFixture()
    resources = RefereeResources(
        database,
        (Track("track", "Offline"),),
        snapshot,
        ControlFixture(database),
        timeline,
    )
    return Harness(
        ServerConfig(RefereeAuth(TOKEN, (SECRET,)), resources, local), timeline
    )


def events_bytes(config):
    with closing(open_database(config.referee.database)) as connection:
        rows = connection.execute(
            "SELECT * FROM events ORDER BY game_id, seq"
        ).fetchall()
    return json.dumps([tuple(row) for row in rows], separators=(",", ":")).encode()


def override_document(revision=1):
    return {
        "base_rev": revision,
        "edits": [
            {"event_seq": 2, "op": "set_camera", "preset": "top"},
            {"event_seq": 2, "op": "set_taunt", "text": "local"},
            {"event_seq": 2, "op": "insert_pause", "after": True, "duration_ms": 4000},
            {"event_seq": 2, "op": "slowmo", "rate": 0.5},
            {"event_seq": 2, "op": "set_think_ms", "duration_ms": 2500},
            {"event_seq": 2, "op": "add_marker", "label": "highlight"},
        ],
    }
