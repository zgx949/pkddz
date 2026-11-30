"""server 层新双流只读观战/归档源；GET不附着或恢复任何运行时。"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from pydantic import TypeAdapter

from pkddz.agents import personas
from pkddz.engine import (
    bid_events,
    bid_observation,
    bid_reducer,
    bid_state,
    build_referee_view,
    fold,
)
from pkddz.server.arena_cost import ArenaLedger
from pkddz.server.media_registry import MediaRegistry
from pkddz.server.showmatch_config import ShowmatchConfig
from pkddz.server.showmatch_history import read_facts, read_play_calls
from pkddz.server.showmatch_models import (
    CanonicalArchive,
    ShowmatchArchive,
    ShowmatchLive,
)
from pkddz.show import (
    ShowmatchCompileInput,
    ShowmatchTimeline,
    compile_showmatch_timeline,
    showmatch_drama_cues,
)
from pkddz.store import JsonObject, StoreError, showmatch
from pkddz.tts import (
    SpeechAudio,
    SpeechRequest,
    TTSProvider,
    supports_expression,
    synthesize_speech,
)

_OBJECT = TypeAdapter(JsonObject)


@dataclass(frozen=True)
class ShowmatchReadResources:
    """固定可信路径/只读费用投影/本地媒体，无registry或controller能力。"""

    database: Path
    config: ShowmatchConfig
    ledger: ArenaLedger
    metadata: Callable[[str], tuple[str, str | None]]
    provider: TTSProvider
    media: MediaRegistry | None = None
    seat_voices: Mapping[int, str] | None = None
    configured_players: tuple[str, ...] = ()


@dataclass(frozen=True)
class CompiledSnapshot:
    """一次只读编译的确定返回值，不持有writer或SDK。"""

    status: str
    error: str | None
    timeline: ShowmatchTimeline | None = None
    play_view: JsonObject | None = None
    thinking: int | None = None


class CollectingSpeech:
    """一次编译收集本地媒体；成功后才登记既有媒体能力库。"""

    def __init__(self, provider: TTSProvider) -> None:
        """不创建新TTS客户端或调用外部API。"""
        self.provider = provider
        self.audios: list[SpeechAudio] = []
        self.expressive = supports_expression(provider)

    async def synthesize(self, text: str, voice_id: str) -> SpeechAudio:
        """委托显式注入提供方；离线验收只使用本地录音。"""
        audio = await self.provider.synthesize(text, voice_id)
        self.audios.append(audio)
        return audio

    async def synthesize_expressive(self, request: SpeechRequest) -> SpeechAudio:
        """Register the actual expressive output, preserving complete identity."""
        audio = await synthesize_speech(self.provider, request)
        self.audios.append(audio)
        return audio


class ShowmatchSource:
    """只读前缀→typed新compiler；桥不确定时保留bid前缀而不伪造play。"""

    def __init__(self, resources: ShowmatchReadResources) -> None:
        """读者不持有JournalOwner、SDK或原engine的写能力。"""
        self.resources = resources

    async def read(self, game_id: str) -> ShowmatchLive:
        """只读实际前缀，失败也不GET修桥或附着账户。"""
        resources = self.resources
        facts = read_facts(resources.database, resources.config, game_id, verify=False)
        state = bid_reducer.fold_bid(facts.journal.records)
        snapshot = await self._compile(facts, state)
        return self._live(facts, state, snapshot)

    async def _compile(
        self, facts: ShowmatchCompileInput, state: bid_state.BidState
    ) -> CompiledSnapshot:
        status, error = self.resources.metadata(state.header.game_id)
        try:
            collector = CollectingSpeech(self.resources.provider)
            timeline = await compile_showmatch_timeline(
                facts,
                collector,
                seat_voices=self.resources.seat_voices,
                best_effort_tts=True,
            )
            if self.resources.media is not None:
                self.resources.media.register_all(collector.audios)
            view, thinking = _play_projection(facts, state, status)
            if status == "running" and state.status == "ACTIVE":
                thinking = state.actor_seat
            return CompiledSnapshot(status, error, timeline, view, thinking)
        except (ValueError, StoreError):
            if status != "history_readonly":
                status = "error"
            return CompiledSnapshot(status, "Showmatch bridge or timeline unconfirmed")

    def _live(
        self,
        facts: ShowmatchCompileInput,
        state: bid_state.BidState,
        snapshot: CompiledSnapshot,
    ) -> ShowmatchLive:
        ledger = self.resources.ledger
        calls, cost, _reserved, cap = ledger.game(state.header.game_id)
        engine_seq = None
        if facts.events:
            engine_seq = facts.events[-1].seq
        return ShowmatchLive.model_validate(
            {
                "game_id": state.header.game_id,
                "status": snapshot.status,
                "phase": _phase(state),
                "cursor": {
                    "journal_seq": facts.journal.records[-1].seq,
                    "engine_seq": engine_seq,
                },
                "roster": state.header.roster,
                "landlord_physical_seat": state.landlord_physical_seat,
                "engine_to_physical": state.engine_to_physical,
                "bid_view": _bid_view(state),
                "play_view": snapshot.play_view,
                "timeline": snapshot.timeline,
                "calls": calls,
                "cost_usd": _money(cost),
                "reserved_usd": format(ledger.reserved, "f"),
                "game_cap_usd": format(cap, "f"),
                "total_cap_usd": format(ledger.config.total_cap_usd, "f"),
                "spent_usd": _money(ledger.spent),
                "spending_blocked": ledger.spending_blocked,
                "configured_players": list(self.resources.configured_players),
                "budget_limit_enabled": ledger.limit_enabled,
                "thinking_physical_seat": snapshot.thinking,
                "error": snapshot.error,
                "drama_cues": showmatch_drama_cues(
                    facts.events,
                    snapshot.timeline,
                    tuple(profile.name for profile in personas.PERSONAS),
                ),
            }
        )

    async def archive(self, game_id: str) -> ShowmatchArchive:
        """调用方必须已通过原裁判认证；不将私有Header放入普通live。"""
        resources = self.resources
        try:
            facts = read_facts(resources.database, resources.config, game_id)
            if (
                facts.game is not None
                and not bid_reducer.fold_bid(facts.journal.records).attached
            ):
                raise ValueError("Showmatch archive bridge unconfirmed")
        except ValueError as error:
            raise StoreError("Showmatch archive unconfirmed") from error
        canonical = None
        if facts.game is not None:
            canonical = CanonicalArchive(
                game=facts.game,
                events=facts.events,
                llm_calls=read_play_calls(resources.database, game_id),
            )
        return ShowmatchArchive(journal=facts.journal, canonical_play=canonical)


def _bid_view(state: bid_state.BidState) -> JsonObject:
    raw = _OBJECT.validate_python(
        showmatch.thaw_json(bid_observation.spectator_view(state))
    )
    if not raw["hands"]:
        raw["hands"], raw["cards_left"] = ["", "", ""], [0, 0, 0]
    raw["last_bid"] = _last_bid(state)
    return raw


def _last_bid(state: bid_state.BidState) -> JsonObject | None:
    for record in reversed(state.records):
        payload = record.typed_payload()
        if isinstance(payload, bid_events.ActionAccepted):
            return {"physical_seat": payload.physical_seat, "action": payload.action}
    return None


def _money(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return format(value, "f")


def _phase(state: bid_state.BidState) -> str:
    if state.status in ("STOPPED", "FINISHED"):
        return "ended"
    if state.attached:
        return "play"
    return "bid"


def _play_projection(
    facts: ShowmatchCompileInput, state: bid_state.BidState, status: str
) -> tuple[JsonObject | None, int | None]:
    if not state.attached:
        return None, None
    actual = fold(facts.events)
    view = _OBJECT.validate_python(
        build_referee_view(actual, budget=None, agents={}, allow_unknown_budget=True)
    )
    thinking = None
    if (
        status == "running"
        and actual.turn_open
        and state.engine_to_physical is not None
    ):
        thinking = state.engine_to_physical[int(actual.next_seat)]
    return view, thinking
