"""Arena 持久席位事实到演出资源；历史读取不依赖运行时或费用账本。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Protocol

from pydantic import JsonValue

from pkddz.engine import GameState, Seat
from pkddz.server.arena.arena_config import ArenaConfig, CachedSpeech, Players
from pkddz.server.roles.seat_roles import (
    Roles,
    RoleSnapshot,
    legacy_names,
    resolve_snapshot,
)
from pkddz.server.roles.seat_roles_service import apply_snapshot, drama_names
from pkddz.server.roles.seat_roles_store import write_snapshot
from pkddz.server.runtime.runtime_registry import RuntimeRegistry
from pkddz.show import SeatPresentation, Timeline, drama_cues
from pkddz.store import JsonObject
from pkddz.tts import MacOSSayProvider, TTSProvider

_LABELS = {
    "deepseek": "DeepSeek",
    "openai": "OpenAI",
    "claude": "Claude",
    "gemini": "Gemini",
    "greedy_bot": "Greedy Bot",
    "random_bot": "Random Bot",
}


def arena_drama(
    state: GameState, timeline: JsonObject, roles: RoleSnapshot | None = None
) -> list[JsonValue]:
    """Only the spectator live envelope receives performance text."""
    names = drama_names(roles)
    cues = drama_cues(state.events, Timeline.model_validate(timeline), names)
    return [cue.model_dump(mode="json") for cue in cues]


def arena_presentations(
    game_id: str,
    seat_map: Mapping[str, str],
    seat_voices: Mapping[int, str] | None = None,
) -> tuple[SeatPresentation, ...] | None:
    """只识别 Arena 建局器写入的完整三席身份；前缀本身不授予展示配置。"""
    if not game_id.startswith("arena-") or set(seat_map) != {"0", "1", "2"}:
        return None
    if not all(_arena_seat(seat, seat_map[str(int(seat))]) for seat in Seat):
        return None
    return tuple(
        _presentation(
            seat, seat_map[str(int(seat))], (seat_voices or {}).get(int(seat), "")
        )
        for seat in Seat
    )


def _arena_seat(seat: Seat, agent_id: str) -> bool:
    return agent_id in {f"arena-{int(seat)}-{kind}" for kind in _LABELS}


def _presentation(seat: Seat, agent_id: str, voice: str = "") -> SeatPresentation:
    kind = agent_id.removeprefix(f"arena-{int(seat)}-")
    return SeatPresentation(
        seat=seat,
        agent_id=agent_id,
        display_name=_LABELS[kind],
        character="local",
        voice=voice,
    )


class TimelineSpeech:
    """静态局沿用清单 TTS；动态局与 Arena live 共享本地语音缓存。"""

    def __init__(
        self,
        manifest: TTSProvider,
        local: TTSProvider | None,
        audio_dir: Path,
        static_games: tuple[str, ...] = (),
    ) -> None:
        """本地提供方只在合成时执行 IO，不读取模型凭据或扫描媒体目录。"""
        self.manifest = manifest
        self.static_games = frozenset(static_games)
        if local is None:
            local = MacOSSayProvider(audio_dir)
        self.arena = CachedSpeech(local)

    def select(self, state: GameState) -> TTSProvider:
        """依据本次只读快照的不可变建局事实选择，不附着运行时。"""
        created = state.created
        if created.game_id in self.static_games:
            return self.manifest
        if arena_presentations(created.game_id, created.payload.seat_map) is not None:
            return self.arena
        return self.manifest


def arena_state_presentations(
    state: GameState, voices: Mapping[int, str] | None
) -> tuple[SeatPresentation, ...]:
    """Validate the persisted classic identity before applying any role sidecar."""
    seats = arena_presentations(
        state.created.game_id, state.created.payload.seat_map, voices
    )
    if seats is None:
        raise ValueError("Invalid Arena seat identity")
    return seats


def persist_arena_roles(
    session: RoleAdmission, game_id: str, players: Players, roles: Roles | None
) -> None:
    """Resolve and publish under the existing admission lock before launch."""
    snapshot = resolve_snapshot(
        game_id,
        roles,
        legacy_names(players),
        voices=getattr(session, "seat_voices", None),
        enabled=session.config.personas_enabled,
    )
    write_snapshot(session.registry.database.path, snapshot)


class RoleAdmission(Protocol):
    """Minimal trusted role inputs; no controller, budget mutation or credentials."""

    registry: RuntimeRegistry

    @property
    def config(self) -> ArenaConfig:
        """The owner keeps the existing trusted performance opt-out."""
        ...


class ArenaPresentations:
    """Shared classic display projection; source compilation uses the unpatched base."""

    registry: RuntimeRegistry
    seat_voices: Mapping[int, str] | None

    def _base_presentations(self, state: GameState) -> Sequence[SeatPresentation]:
        """输出可公开展示的真实席位类型；绝不把 Bot 标成模型。"""
        return arena_state_presentations(state, getattr(self, "seat_voices", None))

    def presentations(self, state: GameState) -> Sequence[SeatPresentation]:
        """Read persistent display resources without changing true agent identities."""
        return apply_snapshot(
            self.registry.database.path, state, self._base_presentations(state)
        )
