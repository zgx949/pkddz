"""server 层只读双流快照和启动对账；GET 不恢复 writer/SDK/账户。"""

import sqlite3
from collections.abc import Mapping
from contextlib import closing
from decimal import Decimal
from pathlib import Path

from pydantic import TypeAdapter

from pkddz.engine import Event, Seat, bid_events, bid_observation, bid_reducer
from pkddz.server.budget.arena_cost import ArenaLedger
from pkddz.server.director.referee_files import require_id
from pkddz.server.showmatch.showmatch_config import ShowmatchConfig
from pkddz.show import SeatPresentation, ShowmatchCompileInput
from pkddz.store import (
    GameRecord,
    LlmCall,
    StoreError,
    read_events,
    read_game,
    read_llm_calls,
    showmatch,
    showmatch_audit,
)

_EVENTS = TypeAdapter(tuple[Event, ...])


def journal_path(config: ShowmatchConfig, game_id: str) -> Path:
    """ID 不能变成任意文件读取路径。"""
    require_id(game_id)
    if not game_id.startswith("showmatch-"):
        raise ValueError("不是showmatch局")
    return config.journal_dir / (game_id + ".json")


def read_facts(
    database: Path, config: ShowmatchConfig, game_id: str, *, verify: bool = True
) -> ShowmatchCompileInput:
    """sidecar 与 SQLite 各自固定前缀，接受跨文件非原子后只读核验。"""
    journal = showmatch.read_showmatch_journal(journal_path(config, game_id))
    state = bid_reducer.fold_bid(journal.records)
    if state.header.game_id != game_id:
        raise ValueError("journal局身份冲突")
    with closing(
        sqlite3.connect(f"{database.absolute().as_uri()}?mode=ro", uri=True)
    ) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        game = read_game(connection, game_id)
        events = _EVENTS.validate_python(read_events(connection, game_id))
    if state.prepared is not None and verify:
        bid_observation.verify_play(state, game, events)
    elif state.prepared is None and (game is not None or events):
        raise ValueError("canonical缺少Prepared")
    return ShowmatchCompileInput(journal, game, events)


def presentations(
    config: ShowmatchConfig,
    game: GameRecord,
    seat_voices: Mapping[int, str] | None = None,
) -> tuple[SeatPresentation, ...]:
    """动态席位只来自可信 journal 的一次映射，不能回落静态假模型名。"""
    journal = showmatch.read_showmatch_journal(journal_path(config, game.id))
    state = bid_reducer.fold_bid(journal.records)
    mapping = state.engine_to_physical
    if mapping is None or state.header.game_id != game.id:
        raise ValueError("动态席位未锁定")
    result = tuple(
        _presentation(
            index, state.header.roster[physical], (seat_voices or {}).get(physical, "")
        )
        for index, physical in enumerate(mapping)
    )
    if {str(item.seat.value): item.agent_id for item in result} != game.seat_map:
        raise ValueError("动态席位与真实canonical冲突")
    return result


def validate_presentations(config: ShowmatchConfig, game: GameRecord) -> None:
    """新归档损坏留给启动账本对账封锁；展示读取仍严格失败，无静态回落。"""
    try:
        presentations(config, game)
    except (OSError, ValueError, StoreError):
        return


def _presentation(
    index: int, seat: bid_events.RosterSeat, voice: str = ""
) -> SeatPresentation:
    return SeatPresentation(
        seat=Seat(index),
        agent_id=seat.participant_id,
        display_name=seat.display_name,
        character="local",
        voice=voice,
    )


def read_play_calls(database: Path, game_id: str) -> tuple[LlmCall, ...]:
    """只读既有 SQL 审计，不打开会迁移或建库的 store 入口。"""
    with closing(
        sqlite3.connect(f"{database.absolute().as_uri()}?mode=ro", uri=True)
    ) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        return tuple(read_llm_calls(connection, game_id))


def reconcile(
    ledger: ArenaLedger, database: Path, config: ShowmatchConfig | None
) -> None:
    """只在启动和付费准入执行；任何不确定差异只能封锁，不能解封。"""
    if not ledger.limit_enabled:
        return
    for game_id in ledger.game_ids():
        if game_id.startswith("showmatch-"):
            _reconcile_game(ledger, database, config, game_id)


def _reconcile_game(
    ledger: ArenaLedger, database: Path, config: ShowmatchConfig | None, game_id: str
) -> None:
    try:
        if config is None:
            raise ValueError("缺少可信归档目录")
        facts = read_facts(database, config, game_id)
        _accounting(ledger, database, facts)
    except (OSError, ValueError, sqlite3.Error, StoreError):
        ledger.uncertain()


def _accounting(
    ledger: ArenaLedger, database: Path, facts: ShowmatchCompileInput
) -> None:
    state = bid_reducer.fold_bid(facts.journal.records)
    sink = showmatch_audit.ShowmatchAuditSink(facts.journal, lambda: 0)
    bid_calls = sink.read_calls(state.header.game_id)
    models = {
        seat.participant_id
        for seat in state.header.roster
        if seat.actor_kind == "model"
    }
    play_calls = tuple(
        call
        for call in read_play_calls(database, state.header.game_id)
        if call.agent_id in models
    )
    started = sum(
        record.type == "BidRequestStarted" for record in facts.journal.records
    )
    calls, spent, reserved, _cap = ledger.game(state.header.game_id)
    conservative = ledger.conservative(state.header.game_id)
    total = sum(
        (_accounted(call, conservative) for call in (*bid_calls, *play_calls)),
        Decimal(0),
    )
    if (
        started != len(bid_calls)
        or calls != started + len(play_calls)
        or reserved
        or spent != total
    ):
        raise ValueError("调用/Started/审计/费用存在未确认差异")


def _accounted(call: LlmCall, conservative: dict[str, Decimal]) -> Decimal:
    if isinstance(call.request, dict):
        attempt = call.request.get("attempt_id")
        if isinstance(attempt, str) and attempt in conservative:
            if not isinstance(call.response, dict):
                raise ValueError("缺少保守核销对应审计")
            accounting = call.response.get("accounting")
            if (
                not isinstance(accounting, dict)
                or accounting.get("complete") is not False
            ):
                raise ValueError("保守核销与原始审计矛盾")
            return conservative[attempt]
    return _exact(call)


def _exact(call: LlmCall) -> Decimal:
    response = call.response
    if not isinstance(response, dict):
        raise ValueError("缺少审计响应")
    accounting = response.get("accounting")
    if not isinstance(accounting, dict) or accounting.get("complete") is not True:
        raise ValueError("费用不完整")
    exact = accounting.get("exact_cost_usd")
    if not isinstance(exact, str):
        raise ValueError("费用不完整")
    result = Decimal(exact)
    if not result.is_finite() or result < 0:
        raise ValueError("费用无效")
    return result
