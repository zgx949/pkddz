"""Arena 跨席/跨局发送前硬预留；独立受控文件，不修改比赛数据库 schema。"""

import fcntl
import json
import os
import stat
import tempfile
from collections.abc import Iterable
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from pkddz.server.arena_budget import ArenaBudget
from pkddz.server.arena_config import ArenaConfig, regular_file

_MILLION = 1_000_000
type Amount = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]


class ArenaBudgetError(RuntimeError):
    """费用不足、账本不完整或持久化失败；绝不可自动重发付费请求。"""


class ArenaBudgetExhaustedError(ArenaBudgetError):
    """已有发送预留后的额度不足；不包含账本身份、持久化或审计故障。"""


class _Game(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    cap: Amount
    spent: Amount = Decimal(0)
    calls: Annotated[StrictInt, Field(ge=0)] = 0
    reservations: dict[str, Amount] = Field(default_factory=dict)
    conservative: dict[str, Amount] = Field(default_factory=dict)


class _Ledger(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    version: Literal[1] = 1
    blocked: StrictBool = False
    games: dict[str, _Game] = Field(default_factory=dict)
    budget: ArenaBudget | None = None


class _Authority:
    """同时锁定 sidecar 与当前账本 inode，并持续核对可信路径身份。"""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.ledger: int | None = None
        self.stamp: tuple[int, ...] = ()
        self.directory = os.open(
            path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        )
        try:
            self.lock_path = path.with_name(path.name + ".lock")
            self.lock = regular_file(self.lock_path, os.O_RDWR | os.O_CREAT)
        except BaseException:
            os.close(self.directory)
            raise
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException:
            self.close()
            raise

    def load(self) -> int:
        descriptor = regular_file(self.path, os.O_RDONLY)
        try:
            # 被移走的 sidecar 不能让第二实例绕过仍活着的账本 inode owner。
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(descriptor)
            raise ArenaBudgetError("Arena ledger ownership unavailable") from None
        except BaseException:
            os.close(descriptor)
            raise
        self.ledger = descriptor
        self.stamp = _stamp(os.fstat(descriptor))
        self.check()
        return os.dup(descriptor)

    def check(self) -> None:
        directory = self.path.parent.stat(follow_symlinks=False)
        pinned = os.fstat(self.directory)
        if not stat.S_ISDIR(directory.st_mode) or _inode(directory) != _inode(pinned):
            raise ValueError("Arena ledger directory identity changed")
        _same_file(self.lock, self.lock_path)
        if self.ledger is not None:
            _same_file(self.ledger, self.path)
            if _stamp(os.fstat(self.ledger)) != self.stamp:
                raise ValueError("Arena ledger content identity changed")
        elif self.path.exists() or self.path.is_symlink():
            raise ValueError("Arena ledger appeared before creation")

    def publish(self, content: str) -> None:
        self.check()
        previous = self.ledger
        self.ledger = _replace(self.path, content)
        self.stamp = _stamp(os.fstat(self.ledger))
        try:
            self.check()
        finally:
            if previous is not None:
                os.close(previous)

    def close(self) -> None:
        if self.ledger is not None:
            os.close(self.ledger)
        os.close(self.lock)
        os.close(self.directory)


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
        self._authority = _Authority(self.path)
        try:
            self.data = self._load()
            if self.data.budget is not None:
                self.config = config.model_copy(update=self.data.budget.model_dump())
            self._validate(self.data)
        except BaseException:
            self._authority.close()
            raise

    def _load(self) -> _Ledger:
        try:
            descriptor = self._authority.load()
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

    def _validate(self, data: _Ledger) -> None:
        for game in data.games.values():
            if _sum(game.conservative.values()) > game.spent:
                raise ArenaBudgetError("Arena conservative settlement conflict")
            if game.conservative.keys() & game.reservations.keys():
                raise ArenaBudgetError("Arena duplicate settlement conflict")
            if game.cap <= 0 or game.cap > self.config.game_cap_usd:
                raise ArenaBudgetError("Arena ledger cap conflict")
            if _committed(game) > game.cap:
                raise ArenaBudgetError("Arena ledger overspent")
        if _sum(_committed(game) for game in data.games.values()) > (
            self.config.total_cap_usd
        ):
            raise ArenaBudgetError("Arena ledger total cap conflict")

    @property
    def committed(self) -> Decimal:
        """返回全部已知支出加全部未释放预留，不把未知当零。"""
        return _sum(_committed(game) for game in self.data.games.values())

    @property
    def reserved(self) -> Decimal:
        """返回服务共享的全部未释放预留。"""
        return _sum(_reserved(game) for game in self.data.games.values())

    @property
    def spent(self) -> Decimal | None:
        """未知结算时返回 None，仍保留最坏预留参与 cap。"""
        if self.data.blocked:
            return None
        return _sum(game.spent for game in self.data.games.values())

    @property
    def worst_case(self) -> Decimal:
        """按可信 context 输入上界及 max_tokens 输出上界预留最高费率。"""
        config = self.config
        amount = (
            config.context_tokens * Fraction(config.input_price_per_m_usd)
            + config.max_tokens * Fraction(config.output_price_per_m_usd)
        ) / _MILLION
        return _decimal(amount)

    def game_ids(self) -> tuple[str, ...]:
        """只读确定序 ID；关闭后仍可读，不检查租约或改变账本。"""
        return tuple(sorted(self.data.games))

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
            _sum((_committed(game), amount)) > game.cap
            or _sum((self.committed, amount)) > self.config.total_cap_usd
        ):
            if game.calls == 0:
                raise ArenaBudgetError("Arena budget exhausted before request")
            raise ArenaBudgetExhaustedError("Arena budget exhausted before request")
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
        game.spent = _sum((game.spent, amount))
        del game.reservations[attempt]
        self._save()

    def uncertain(self) -> None:
        """未知、取消、超时、HTTP失败保留原预留并持久化全局阻断。"""
        self.data.blocked = True
        self._save()

    def settle_conservative(self, game_id: str, attempt: str) -> None:
        """网络中断按已落盘预留全额核销，保留逐次见证且不封锁其他局。"""
        self._require_open()
        game = self.data.games[game_id]
        amount = game.reservations[attempt]
        game.conservative[attempt] = amount
        self.settle(game_id, attempt, amount)

    def conservative(self, game_id: str) -> dict[str, Decimal]:
        """只读保守核销见证；用于核对费用不完整的原始审计。"""
        return dict(self.data.games[game_id].conservative)

    def update_budget(self, budget: ArenaBudget) -> None:
        """共享活局与新局立即应用；不能降低到已花或在途预留以下。"""
        self._require_open()
        if self.committed > budget.total_cap_usd or any(
            _committed(game) > budget.game_cap_usd for game in self.data.games.values()
        ):
            raise ValueError("预算不能低于已支出与在途预留")
        self.data.budget = budget
        for game in self.data.games.values():
            game.cap = budget.game_cap_usd
        self._save()
        self.config = self.config.model_copy(update=budget.model_dump())

    def reconcile_conservative(self) -> None:
        """调用方锁内确认无活跃/在途局后，将未知预留全额计入已花并解封。"""
        self._require_open()
        if not self.data.blocked and not any(
            game.reservations for game in self.data.games.values()
        ):
            return
        candidate = self.data.model_copy(deep=True)
        for game in candidate.games.values():
            game.conservative.update(game.reservations)
            game.spent = _committed(game)
            game.reservations.clear()
        candidate.blocked = False
        self._validate(candidate)
        previous = self.data
        self.data = candidate
        try:
            self._save()
        except ArenaBudgetError:
            self.data = previous
            self.data.blocked = True
            raise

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
        try:
            self._authority.check()
        except (OSError, ValueError):
            self.data.blocked = True
            raise ArenaBudgetError("Arena ledger identity unavailable") from None

    def _save(self) -> None:
        # 失败以后也不放行下一次网络；内存状态保持最保守归属。
        try:
            self._authority.publish(self.data.model_dump_json(exclude_none=True))
        except (OSError, ValueError):
            self.data.blocked = True
            raise ArenaBudgetError("Arena ledger persistence unavailable") from None

    def close(self) -> None:
        """仅资源所有者释放稳定文件锁，幂等且不删除持久化支出。"""
        if not self._closed:
            self._closed = True
            self._authority.close()


def _reserved(game: _Game) -> Decimal:
    return _sum(game.reservations.values())


def _committed(game: _Game) -> Decimal:
    return _sum((game.spent, _reserved(game)))


def _sum(values: Iterable[Decimal]) -> Decimal:
    return _decimal(sum((Fraction(value) for value in values), Fraction(0)))


def _decimal(value: Fraction) -> Decimal:
    # 与既有费用数学相同：有限十进制仅含 2/5 分母，足够精度保证精确终止。
    precision = len(str(abs(value.numerator))) + len(str(value.denominator))
    with localcontext() as context:
        context.prec = max(context.prec, precision)
        return Decimal(value.numerator) / Decimal(value.denominator)


def _inode(metadata: os.stat_result) -> tuple[int, int]:
    return metadata.st_dev, metadata.st_ino


def _stamp(metadata: os.stat_result) -> tuple[int, ...]:
    return (
        *_inode(metadata),
        metadata.st_size,
        metadata.st_mtime_ns,
        metadata.st_ctime_ns,
    )


def _same_file(descriptor: int, path: Path) -> None:
    actual = path.stat(follow_symlinks=False)
    expected = os.fstat(descriptor)
    if (
        not stat.S_ISREG(actual.st_mode)
        or actual.st_nlink != 1
        or expected.st_nlink != 1
        or _inode(actual) != _inode(expected)
    ):
        raise ValueError("Arena ledger file identity changed")


def _pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate Arena ledger key")
        result[key] = value
    return result


def _replace(path: Path, content: str) -> int:
    if path.exists() or path.is_symlink():
        os.close(regular_file(path, os.O_RDONLY))
    descriptor, temporary = tempfile.mkstemp(prefix=".arena-", dir=path.parent)
    temporary_path = Path(temporary)
    try:
        # 新 inode 在发布前已加锁；旧 inode 仅在 owner 接管新 FD 后才关闭。
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with os.fdopen(descriptor, "w", encoding="utf-8", closefd=False) as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        temporary_path.replace(path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise
    finally:
        temporary_path.unlink(missing_ok=True)
