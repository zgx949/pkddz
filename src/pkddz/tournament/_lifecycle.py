"""tournament 建局/恢复边界；元数据、初始事件与缓存在同一事务提交。"""

import hashlib
import json
import sqlite3
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from itertools import chain

from pydantic import TypeAdapter

from pkddz.engine import Dealt, Event, GameCreated, GameState, fold
from pkddz.store import (
    GameCache,
    GameRecord,
    append_events,
    create_game,
    read_events,
    read_game,
    transaction,
    update_game_cache,
)
from pkddz.tournament.config import ConfigError, LoadedTrack
from pkddz.tournament.dealset import Deal, canonical_bytes, dealset_id
from pkddz.tournament.rotation import Rotation, rotations

_EVENT = TypeAdapter(Event)


@dataclass(frozen=True)
class ScheduledGame:
    """不可变建局计划，game_id 由赛道/牌组/轮座唯一确定。"""

    record: GameRecord
    rotation: Rotation


def schedule(track: LoadedTrack) -> tuple[ScheduledGame, ...]:
    """按牌组顺序及 perm_idx 展开六轮座，不预先创建 games。"""
    groups = [_deal_schedule(track, deal.idx) for deal in track.dealset.deals]
    return tuple(chain.from_iterable(groups))


def _deal_schedule(track: LoadedTrack, idx: int) -> tuple[ScheduledGame, ...]:
    return tuple(
        _scheduled(track, rotation)
        for rotation in rotations(track.dealset.deals[idx], track.config.agents)
    )


def _scheduled(track: LoadedTrack, rotation: Rotation) -> ScheduledGame:
    identity = f"{track.config.id}:{dealset_id(track.dealset)}"
    identity += f":{rotation.deal.idx}:{rotation.perm_idx}"
    record = GameRecord(
        id=hashlib.sha256(identity.encode()).hexdigest(),
        track_id=track.config.id,
        deal_id=f"{dealset_id(track.dealset)}:{rotation.deal.idx}",
        perm_idx=rotation.perm_idx,
        seat_map=rotation.seat_map,
    )
    return ScheduledGame(record, rotation)


def register_track(connection: sqlite3.Connection, track: LoadedTrack) -> None:
    """保存复核输入；同一赛道改变比赛语义时拒绝复用原有稳定局 ID。"""
    identity = dealset_id(track.dealset)
    config = _fingerprint(track)
    with transaction(connection):
        previous = connection.execute(
            "SELECT config_json FROM tracks WHERE id = ?", (track.config.id,)
        ).fetchone()
        if previous is not None and previous[0] != config:
            raise ConfigError("同一赛道已有不同配置；请使用新赛道 id")
        connection.execute(
            "INSERT OR IGNORE INTO tracks VALUES (?, ?, ?, ?, ?)",
            (
                track.config.id,
                track.config.name,
                identity,
                json.dumps(track.config.agents),
                config,
            ),
        )
        connection.execute(
            "INSERT OR IGNORE INTO dealsets VALUES (?, ?, ?, ?, ?, ?)",
            (
                identity,
                track.dealset.seed,
                len(track.dealset.deals),
                track.rules.version,
                canonical_bytes(track.dealset).decode(),
                _utc(),
            ),
        )
        for agent in track.agents:
            _register_agent(connection, agent.model_dump_json())
        _register_deals(connection, track)


def _register_agent(connection: sqlite3.Connection, content: str) -> None:
    agent = json.loads(content)
    fingerprint = hashlib.sha256(content.encode()).hexdigest()
    previous = connection.execute(
        "SELECT config_hash FROM agents WHERE id = ?", (agent["id"],)
    ).fetchone()
    if previous is not None and previous[0] != fingerprint:
        raise ConfigError("同一选手 id 已有不同配置；请使用新选手 id")
    connection.execute(
        "INSERT OR IGNORE INTO agents VALUES (?, ?, ?, ?, ?, ?)",
        (
            agent["id"],
            agent["provider"],
            agent["model_id"],
            json.dumps(agent["params"]),
            agent["prompt_version"],
            fingerprint,
        ),
    )


def _register_deals(connection: sqlite3.Connection, track: LoadedTrack) -> None:
    identity = dealset_id(track.dealset)
    for deal in track.dealset.deals:
        _register_deal(connection, identity, deal)


def _register_deal(connection: sqlite3.Connection, identity: str, deal: Deal) -> None:
    connection.execute(
        "INSERT OR IGNORE INTO deals VALUES (?, ?, ?, ?, ?, ?)",
        (
            f"{identity}:{deal.idx}",
            identity,
            deal.idx,
            json.dumps(deal.hands),
            json.dumps(deal.bottom),
            deal.landlord_seat,
        ),
    )


def _fingerprint(track: LoadedTrack) -> str:
    return json.dumps(
        {
            "track": track.config.model_dump(mode="json"),
            "agents": [agent.model_dump(mode="json") for agent in track.agents],
            "rules": asdict(track.rules),
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def _utc() -> str:
    return datetime.now(UTC).isoformat()


def load_game(connection: sqlite3.Connection, plan: ScheduledGame) -> GameState | None:
    """恢复只折叠真实事件，并校验 games 身份；不信任终局缓存。"""
    record = read_game(connection, plan.record.id)
    if record is None:
        return None
    _validate_record(record, plan.record)
    events = [_EVENT.validate_python(raw) for raw in read_events(connection, record.id)]
    state = fold(events)
    payload = state.created.payload
    if (payload.deal_id, payload.perm_idx, dict(payload.seat_map)) != (
        record.deal_id,
        record.perm_idx,
        record.seat_map,
    ):
        raise ConfigError("建局事件与元数据身份不符")
    _repair_cache(connection, record, state)
    return state


def _repair_cache(
    connection: sqlite3.Connection, record: GameRecord, state: GameState
) -> None:
    result = None
    finished_at = None
    if state.result is not None:
        result = state.result.payload.model_dump(mode="json")
        finished_at = state.result.ts
    cache = GameCache.model_validate(
        {
            "status": state.status.value,
            "result": result,
            "started_at": state.created.ts,
            "finished_at": finished_at,
        }
    )
    current = record.model_dump(include=set(GameCache.model_fields))
    if current != cache.model_dump():
        # 缓存不是事实来源；恢复时修正缓存，避免已完成局在统计层仍显示 PLAYING。
        update_game_cache(connection, record.id, cache)


def _validate_record(record: GameRecord, expected: GameRecord) -> None:
    if (record.track_id, record.deal_id, record.perm_idx, record.seat_map) != (
        expected.track_id,
        expected.deal_id,
        expected.perm_idx,
        expected.seat_map,
    ):
        raise ConfigError("持久化游戏与轮座计划身份不符")


def create_scheduled(
    connection: sqlite3.Connection, plan: ScheduledGame, track: LoadedTrack
) -> GameState:
    """原子保存 GameCreated/Dealt 与 DEALT 缓存，失败不遗留空壳局。"""
    created = _created(plan, track)
    dealt = _dealt(plan, created.ts)
    state = fold((created, dealt))
    with transaction(connection):
        create_game(connection, plan.record)
        append_events(
            connection,
            plan.record.id,
            [created.model_dump(mode="json"), dealt.model_dump(mode="json")],
        )
        update_game_cache(
            connection, plan.record.id, GameCache(status="DEALT", started_at=created.ts)
        )
    return state


def _created(plan: ScheduledGame, track: LoadedTrack) -> GameCreated:
    return GameCreated.model_validate(
        {
            "type": "GameCreated",
            "game_id": plan.record.id,
            "seq": 0,
            "ts": _utc(),
            "game_clock_ms": 0,
            "payload": {
                "deal_id": plan.record.deal_id,
                "dealset_id": dealset_id(track.dealset),
                "perm_idx": plan.record.perm_idx,
                "seat_map": plan.record.seat_map,
                "rules_version": track.rules.version,
                "rules_config": asdict(track.rules),
                "prompt_version": track.agents[0].prompt_version,
            },
        }
    )


def _dealt(plan: ScheduledGame, ts: str) -> Dealt:
    deal = plan.rotation.deal
    hands = (tuple(sorted((*deal.hands[0], *deal.bottom))), *deal.hands[1:])
    return Dealt.model_validate(
        {
            "type": "Dealt",
            "game_id": plan.record.id,
            "seq": 1,
            "ts": ts,
            "game_clock_ms": 0,
            "payload": {"hands": hands, "bottom": deal.bottom, "landlord_seat": 0},
        }
    )
