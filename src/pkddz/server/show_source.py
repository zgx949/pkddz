"""server 只读事实快照到公开 show 编译器的显式适配，不构造 TTS 客户端。"""

import sqlite3
from collections.abc import Callable, Sequence
from contextlib import closing
from pathlib import Path

from pydantic import TypeAdapter

from pkddz.engine import Event, FoldError, GameState, fold
from pkddz.server.director.referee_files import require_id
from pkddz.server.director.referee_models import Overrides, RefereeError
from pkddz.server.director.referee_store import _require_database
from pkddz.server.media_registry import MediaRegistry
from pkddz.server.roles.seat_roles_service import apply_snapshot
from pkddz.server.roles.seat_roles_store import read_snapshot
from pkddz.show import Overrides as ShowOverrides
from pkddz.show import SeatPresentation, Timeline, apply_overrides, compile_timeline
from pkddz.store import JsonObject, StoreError, read_events, read_game
from pkddz.tts import (
    SpeechAudio,
    SpeechRequest,
    TTSProvider,
    supports_expression,
    synthesize_speech,
)

_EVENTS = TypeAdapter(list[Event])
_SEATS = TypeAdapter(tuple[SeatPresentation, ...])


class _CollectingTTSProvider:
    """一次 read 的局部收集器，合成过程中不授予媒体读取能力。"""

    def __init__(self, provider: TTSProvider) -> None:
        self._provider = provider
        self.audios: list[SpeechAudio] = []
        self.expressive = supports_expression(provider)

    async def synthesize(self, text: str, voice_id: str) -> SpeechAudio:
        audio = await self._provider.synthesize(text, voice_id)
        self.audios.append(audio)
        return audio

    async def synthesize_expressive(self, request: SpeechRequest) -> SpeechAudio:
        audio = await synthesize_speech(self._provider, request)
        self.audios.append(audio)
        return audio


class ShowTimelineSource:
    """从已有 SQLite 的完整事件重编译；依赖全部由可信装配方注入。

    缺库/坏事实/编译失败抛安全 RefereeError(503)，缺局抛 404；
    取消原样传播，成功后才一次登记本次媒体，不写事实或覆盖文件。
    """

    def __init__(
        self,
        database: Path,
        seats: Callable[[GameState], Sequence[SeatPresentation]],
        tts: TTSProvider | Callable[[GameState], TTSProvider],
        media_registry: MediaRegistry | None = None,
        *,
        best_effort_tts: bool = False,
    ) -> None:
        """保存已存在库路径、可信座位回调、显式 TTS 和可选媒体能力库。"""
        self._database = database
        self._seats = seats
        self._tts = tts
        self._media_registry = media_registry
        self._best_effort_tts = best_effort_tts

    def identity(self, game_id: str) -> str:
        """Include the complete immutable role configuration in source cache keys."""
        snapshot = read_snapshot(self._database, game_id)
        if snapshot is not None:
            return snapshot.identity
        return "legacy"

    async def read(self, game_id: str, overrides: Overrides | None) -> JsonObject:
        """读取单事务快照并关闭连接，再公开 fold/完整重编译和登记。"""
        require_id(game_id)
        _require_database(self._database)
        try:
            raw = _snapshot(self._database, game_id)
            events = _EVENTS.validate_python(raw)
            state = fold(events)
            seats = _SEATS.validate_python(
                apply_snapshot(self._database, state, self._seats(state))
            )
            provider = self._tts
            if callable(provider):
                provider = provider(state)
            collector = _CollectingTTSProvider(provider)
            timeline = await self._compile(events, seats, collector, overrides)
            snapshot = read_snapshot(self._database, game_id)
            if overrides is None and snapshot is not None:
                timeline = timeline.model_copy(update={"rev": snapshot.revision()})
            result = timeline.model_dump(mode="json")
            if self._media_registry is not None:
                self._media_registry.register_all(collector.audios)
            return result
        except (
            sqlite3.Error,
            StoreError,
            FoldError,
            ValueError,
            TypeError,
            KeyError,
        ) as error:
            if isinstance(error, RefereeError):
                raise
            raise RefereeError(503, "Timeline unavailable") from error

    async def _compile(
        self,
        events: Sequence[Event],
        seats: Sequence[SeatPresentation],
        collector: _CollectingTTSProvider,
        document: Overrides | None,
    ) -> Timeline:
        if document is None:
            return await compile_timeline(
                events, seats, collector, best_effort_tts=self._best_effort_tts
            )
        converted = ShowOverrides.model_validate_json(document.model_dump_json())
        return await apply_overrides(
            events,
            seats,
            collector,
            converted,
            expected_base_rev=document.base_rev,
            best_effort_tts=self._best_effort_tts,
        )


def _snapshot(database: Path, game_id: str) -> list[JsonObject]:
    # mode=ro 关闭 exists→connect 竞态的建库能力；不调用会迁移的 open_database。
    with closing(
        sqlite3.connect(f"{database.absolute().as_uri()}?mode=ro", uri=True)
    ) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        if read_game(connection, game_id) is None:
            raise RefereeError(404, "Game not found")
        return read_events(connection, game_id, from_seq=0)
