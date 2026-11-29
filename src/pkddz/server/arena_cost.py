"""Arena 跨席/跨局发送前硬预留；独立受控文件，不修改比赛数据库 schema。"""

import fcntl
import json
import os
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from pkddz.server.arena_config import ArenaConfig, regular_file

_MILLION = Decimal(1_000_000)
type Amount = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]


class ArenaBudgetError(RuntimeError):
    """费用不足、账本不完整或持久化失败；绝不可自动重发付费请求。"""


class _Game(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    cap: Amount
    spent: Amount = Decimal(0)
    calls: Annotated[StrictInt, Field(ge=0)] = 0
    reservations: dict[str, Amount] = Field(default_factory=dict)


class _Ledger(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    version: Literal[1] = 1
    blocked: StrictBool = False
    games: dict[str, _Game] = Field(default_factory=dict)


class ArenaLedger:
    """单实例持整生命周期文件锁；每次发送前 fsync + 同目录原子替换。

    所有可变操作在单 loop 同步完成，没有 await 窗口。稳定 sidecar 锁不因账本
    原子替换而丢失；重启看到任何未结 reservation 立即全局 fail-closed。
    """

    def __init__(self, config: ArenaConfig) -> None:
        """取得独占锁后只读恢复；坏文件不覆盖，不重置累计额度。"""
        self.config = config
        self.path = config.ledger_path
        self._closed = False
        self._lock = regular_file(
            self.path.with_name(self.path.name + ".lock"), os.O_RDWR | os.O_CREAT
        )
        try:
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.data = self._load()
            self._validate()
        except BaseException:
            os.close(self._lock)
            raise

    def _load(self) -> _Ledger:
        try:
            descriptor = regular_file(self.path, os.O_RDONLY)
        except FileNotFoundError:
            self.data = _Ledger()
            self._save()
            return self.data
        with os.fdopen(descriptor, encoding="utf-8") as source:
            document = json.load(source, object_pairs_hook=_pairs)
        data = _Ledger.model_validate(document)
        if any(game.reservations for game in data.games.values()):
            data.blocked = True
        return data

    def _validate(self) -> None:
        for game in self.data.games.values():
            if game.cap <= 0 or game.cap > self.config.game_cap_usd:
                raise ArenaBudgetError("Arena ledger cap conflict")
            if game.spent + sum(game.reservations.values()) > game.cap:
                raise ArenaBudgetError("Arena ledger overspent")
        if self.committed > self.config.total_cap_usd:
            raise ArenaBudgetError("Arena ledger total cap conflict")

    @property
    def committed(self) -> Decimal:
        """返回全部已知支出加全部未释放预留，不把未知当零。"""
        return sum((_committed(game) for game in self.data.games.values()), Decimal(0))

    @property
    def reserved(self) -> Decimal:
        """返回服务共享的全部未释放预留。"""
        return sum((_reserved(game) for game in self.data.games.values()), Decimal(0))

    @property
    def spent(self) -> Decimal | None:
        """未知结算时返回 None，仍保留最坏预留参与 cap。"""
        if self.data.blocked:
            return None
        return sum((game.spent for game in self.data.games.values()), Decimal(0))

    @property
    def worst_case(self) -> Decimal:
        """按可信 context 输入上界及 max_tokens 输出上界预留最高费率。"""
        config = self.config
        return (
            config.context_tokens * config.input_price_per_m_usd
            + config.max_tokens * config.output_price_per_m_usd
        ) / _MILLION

    def create(self, game_id: str, cap: Decimal) -> None:
        """新局先保存费用身份；不能重用 ID 或抬高可信封顶。"""
        self._require_open()
        if game_id in self.data.games or not 0 < cap <= self.config.game_cap_usd:
            raise ArenaBudgetError("Arena game cap conflict")
        self.data.games[game_id] = _Game(cap=cap)
        self._save()

    def reserve(self, game_id: str, attempt: str) -> None:
        """网络前先落盘共享 reservation；任何未确认支出均阻止新付费。"""
        self._require_open()
        game = self.data.games[game_id]
        amount = self.worst_case
        if self.data.blocked or attempt in game.reservations:
            raise ArenaBudgetError("Arena spending requires trusted reconciliation")
        if (
            _committed(game) + amount > game.cap
            or self.committed + amount > self.config.total_cap_usd
        ):
            raise ArenaBudgetError("Arena budget exhausted before request")
        game.reservations[attempt] = amount
        game.calls += 1
        self._save()

    def settle(self, game_id: str, attempt: str, amount: Decimal) -> None:
        """仅完整合法 usage 可释放差额；超出上界视为未确认并全局封闭。"""
        self._require_open()
        game = self.data.games[game_id]
        reserved = game.reservations[attempt]
        if not amount.is_finite() or not 0 <= amount <= reserved:
            self.uncertain()
            raise ArenaBudgetError("Arena usage exceeds trusted reservation")
        game.spent += amount
        del game.reservations[attempt]
        self._save()

    def uncertain(self) -> None:
        """未知、取消、超时、HTTP失败保留原预留并持久化全局阻断。"""
        self.data.blocked = True
        self._save()

    def game(self, game_id: str) -> tuple[int, Decimal | None, Decimal, Decimal]:
        """只读单局调用数、诚实已花费、未释放预留、单局上限。"""
        game = self.data.games[game_id]
        spent: Decimal | None = game.spent
        if game.reservations and self.data.blocked:
            spent = None
        return game.calls, spent, _reserved(game), game.cap

    def _require_open(self) -> None:
        if self._closed:
            raise ArenaBudgetError("Arena ledger closed")

    def _save(self) -> None:
        # 失败以后也不放行下一次网络；内存状态保持最保守归属。
        try:
            _replace(self.path, self.data.model_dump_json())
        except (OSError, ValueError):
            self.data.blocked = True
            raise ArenaBudgetError("Arena ledger persistence unavailable") from None

    def close(self) -> None:
        """仅资源所有者释放稳定文件锁，幂等且不删除持久化支出。"""
        if not self._closed:
            self._closed = True
            os.close(self._lock)


def _reserved(game: _Game) -> Decimal:
    return sum(game.reservations.values(), Decimal(0))


def _committed(game: _Game) -> Decimal:
    return game.spent + _reserved(game)


def _pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate Arena ledger key")
        result[key] = value
    return result


def _replace(path: Path, content: str) -> None:
    if path.exists() or path.is_symlink():
        os.close(regular_file(path, os.O_RDONLY))
    descriptor, temporary = tempfile.mkstemp(prefix=".arena-", dir=path.parent)
    temporary_path = Path(temporary)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        temporary_path.replace(path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        temporary_path.unlink(missing_ok=True)
