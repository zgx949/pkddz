"""store 层的 05 §7 导出元数据组装；事件行包装须按中央冻结契约实现。"""

import sqlite3

from pydantic import BaseModel, ConfigDict, field_validator

from pkddz.store.games import read_game
from pkddz.store.models import GameRecord, JsonObject, StoreError, utc_timestamp
from pkddz.store.repo import read_events


class ExportAgent(BaseModel):
    """05 §7 的模型配置快照，只包含 id/provider/model_id/params。"""

    model_config = ConfigDict(frozen=True, extra="forbid")
    id: str
    provider: str
    model_id: str
    params: JsonObject


class ExportContext(BaseModel):
    """调用方注入的三座模型配置与导出时刻；不读取时钟或环境变量。"""

    model_config = ConfigDict(frozen=True, extra="forbid")
    agents: dict[str, ExportAgent]
    exported_at: str

    @field_validator("exported_at")
    @classmethod
    def validate_timestamp(cls, value: str) -> str:
        """验证 UTC 并保留原文本。"""
        utc_timestamp(value)
        return value

    @field_validator("agents")
    @classmethod
    def validate_seats(cls, value: dict[str, ExportAgent]) -> dict[str, ExportAgent]:
        """拒绝缺失或额外座位。"""
        if set(value) != {"0", "1", "2"}:
            raise ValueError("agents 必须包含且仅包含三个座位")
        return value


def build_metadata(
    connection: sqlite3.Connection, game_id: str, context: ExportContext
) -> JsonObject:
    """从建局事实和配置快照生成 meta；不完整或矛盾数据抛 StoreError。

    规则和提示词版本来自 GameCreated，不能使用导出时的默认配置替换历史。
    此函数只组装 meta，落盘前仍须经统一 redact/encode_json。
    """
    game = read_game(connection, game_id)
    events = read_events(connection, game_id)
    if game is None or not events or events[0]["type"] != "GameCreated":
        raise StoreError("导出需要游戏及 seq=0 的 GameCreated")
    created = events[0]["payload"]
    if not isinstance(created, dict):
        raise StoreError("GameCreated.payload 必须为对象")
    _check_metadata(game, created, context)
    return {
        "type": "meta",
        "game_id": game_id,
        "track_id": game.track_id,
        "dealset_id": created["dealset_id"],
        "rules_version": created["rules_version"],
        "rules_config": created["rules_config"],
        "prompt_version": created["prompt_version"],
        "agents": context.model_dump(mode="json")["agents"],
        "exported_at": context.exported_at,
    }


def _check_metadata(
    game: GameRecord, created: JsonObject, context: ExportContext
) -> None:
    required = {"dealset_id", "rules_version", "rules_config", "prompt_version"}
    if not required <= created.keys():
        raise StoreError("GameCreated 缺少导出必需字段")
    if (created.get("deal_id"), created.get("perm_idx"), created.get("seat_map")) != (
        game.deal_id,
        game.perm_idx,
        game.seat_map,
    ):
        raise StoreError("games 元数据与 GameCreated 不一致")
    for seat, agent in context.agents.items():
        if agent.id != game.seat_map[seat]:
            raise StoreError("导出模型配置与 seat_map 不一致")
