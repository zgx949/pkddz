"""engine 层的单调比赛时间与可信剩余快照；时钟由调用方注入。"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import StrEnum, auto

from pkddz.engine.events import Budget

type MillisecondClock = Callable[[], int]
_DEFAULT_TIME_MS = 120000
_DEFAULT_QUERIES = 16
_DEFAULT_SUBMITS = 2
_OFF_TURN_QUERIES = 10


class BudgetClockError(ValueError):
    """时钟输入无效或单调时钟倒退；不会静默修正计费时间。"""


class BudgetError(ValueError):
    """预算操作非法；调用方负责转换为错误响应或判罚事件。"""


class BudgetExhaustedError(BudgetError):
    """指定调用配额或回合时间耗尽；不在此模块决定胜负。"""


class CallKind(StrEnum):
    """查询与提交的独立配额类别。"""

    QUERY = auto()
    SUBMIT = auto()


class CallOutcome(StrEnum):
    """调用边界归责；未知故障保守计费并记录原因（Q015）。"""

    SUCCESS = auto()
    PLAYER_FAILURE = auto()
    UNKNOWN = auto()


class CallStatus(StrEnum):
    """同一调用只允许一种最终结算。"""

    RESERVED = auto()
    COMMITTED = auto()
    ROLLED_BACK = auto()


@dataclass(frozen=True)
class Reservation:
    """调用预留及审计信息；回滚后的同 ID 不重新预留。"""

    kind: CallKind
    started_ms: int
    request_id: str
    status: CallStatus = CallStatus.RESERVED
    outcome: CallOutcome | None = None
    reason: str = ""


def _milliseconds(value: int) -> None:
    if type(value) is not int or value < 0:
        raise BudgetClockError("毫秒值必须为非负整数")


@dataclass(frozen=True)
class BudgetClock:
    """不可变单调采样与累计时间；非负整数校验失败抛 BudgetClockError。"""

    sampled_ms: int
    elapsed_ms: int = 0

    def __post_init__(self) -> None:
        """验证恢复值，拒绝布尔值和负值。"""
        _milliseconds(self.sampled_ms)
        _milliseconds(self.elapsed_ms)


def start_clock(clock: MillisecondClock, *, elapsed_ms: int = 0) -> BudgetClock:
    """从注入时钟建立采样；恢复时只保留已计比赛时间。

    Args:
        clock: 返回单调整数毫秒的无参函数。
        elapsed_ms: 已持久化比赛时间；不把进程停机时间加入预算。

    Returns:
        独立于其他局的不可变时钟。

    Raises:
        BudgetClockError: 时钟读数或恢复时间无效。
    """
    return BudgetClock(sampled_ms=clock(), elapsed_ms=elapsed_ms)


def sample_clock(state: BudgetClock, clock: MillisecondClock) -> BudgetClock:
    """累计两次单调采样之间的时间；相同读数不重复扣时。

    Args:
        state: 上次采样；调用方须保存返回值用于下次采样。
        clock: 返回单调整数毫秒的注入时钟。

    Returns:
        新时钟状态，不修改输入。

    Raises:
        BudgetClockError: 读数无效或倒退。
    """
    now_ms = clock()
    _milliseconds(now_ms)
    if now_ms < state.sampled_ms:
        raise BudgetClockError("单调时钟不得倒退")
    return replace(
        state,
        sampled_ms=now_ms,
        elapsed_ms=state.elapsed_ms + now_ms - state.sampled_ms,
    )


def remaining_budget(initial: Budget, elapsed_ms: int) -> Budget:
    """由当前计费时间和调用方可信计数余额生成冻结 wire 快照。

    Args:
        initial: 当前查询/提交余额及该回合计时前的时间余额。
        elapsed_ms: 该回合累计应计时间，不能传整局累计时间。

    Returns:
        时间余额下限为零的三字段 Budget，不修改输入。计数保持原样。

    Raises:
        BudgetClockError: 应计时间不是非负整数。
    """
    _milliseconds(elapsed_ms)
    return Budget(
        time_left_ms=max(0, initial.time_left_ms - elapsed_ms),
        queries_left=initial.queries_left,
        submits_left=initial.submits_left,
    )


class TurnBudget:
    """单回合串行预算账户；由调用方在局锁内使用，不执行 IO。

    可变账户封装当前采样和调用表，以原子方法避免重复扣费。每回合新建，
    不从初始 TurnStarted 快照推断实时余额。平台失败须 rollback，
    玩家失败 commit；重试沿用逻辑 request_id、换内部 call_id，已回滚
    attempt 不重开。调用方见返回 COMMITTED 必须重放业务响应、不再执行。
    """

    def __init__(self, clock: MillisecondClock, initial: Budget | None = None) -> None:
        """注入整数毫秒时钟和可信剩余预算；默认120秒、16查询、2提交。"""
        if initial is None:
            initial = Budget(
                time_left_ms=_DEFAULT_TIME_MS,
                queries_left=_DEFAULT_QUERIES,
                submits_left=_DEFAULT_SUBMITS,
            )
        self._initial = initial
        self._clock = clock
        self._time = start_clock(clock)
        self._is_suspended = False
        self._calls: dict[str, Reservation] = {}
        self._replays: dict[str, str] = {}
        self._committed: dict[str, str] = {}
        self._request_kinds: dict[str, CallKind] = {}
        self._timings: dict[str, tuple[int, bool | None]] = {}

    def _sample(self) -> BudgetClock:
        if self._is_suspended:
            return self._time
        return sample_clock(self._time, self._clock)

    def _require_running(self) -> None:
        if self._is_suspended:
            raise BudgetError("暂停期间禁止预留或提交结算")

    def snapshot(self) -> Budget:
        """返回当前可信三字段余额；耗尽后归零，暂停时冻结。"""
        self._time = self._sample()
        queries = self._used(CallKind.QUERY)
        submits = self._used(CallKind.SUBMIT)
        return remaining_budget(
            Budget(
                time_left_ms=self._initial.time_left_ms,
                queries_left=self._initial.queries_left - queries,
                submits_left=self._initial.submits_left - submits,
            ),
            self._time.elapsed_ms,
        )

    def _used(self, kind: CallKind) -> int:
        return sum(
            call.kind == kind and call.status != CallStatus.ROLLED_BACK
            for call in self._calls.values()
        )

    def reserve(
        self, call_id: str, kind: CallKind, *, request_id: str | None = None
    ) -> Reservation:
        """预留一次配额；同 ID 幂等，类别冲突、并行预留或耗尽报错。

        call_id 是内部唯一 attempt，request_id 是重试稳定的逻辑身份；
        省略 request_id 时与 call_id 相同。串行限制避免重叠退款区间。
        """
        self._require_running()
        if not isinstance(call_id, str) or not call_id:
            raise BudgetError("call_id 必须为非空字符串")
        if not isinstance(kind, CallKind):
            raise BudgetError("调用类别必须为 CallKind")
        if request_id is None:
            request_id = call_id
        if not isinstance(request_id, str) or not request_id:
            raise BudgetError("request_id 必须为非空字符串")
        existing = self._existing(call_id, request_id, kind)
        if existing is not None:
            return existing
        self._require_no_pending()
        snapshot = self.snapshot()
        left = snapshot.queries_left
        if kind == CallKind.SUBMIT:
            left = snapshot.submits_left
        if snapshot.time_left_ms == 0 or left == 0:
            raise BudgetExhaustedError("时间或指定调用配额耗尽")
        call = Reservation(kind, self._time.elapsed_ms, request_id)
        self._calls[call_id] = call
        self._request_kinds[request_id] = kind
        return call

    def _existing(
        self, call_id: str, request_id: str, kind: CallKind
    ) -> Reservation | None:
        previous_kind = self._request_kinds.get(request_id)
        if previous_kind is not None and previous_kind != kind:
            raise BudgetError("逻辑请求不能变更类别")
        canonical = self._replays.get(call_id, call_id)
        if canonical in self._calls:
            call = self._calls[canonical]
            self._check_identity(call, request_id, kind)
            return call
        committed = self._committed.get(request_id)
        if committed is None:
            return None
        call = self._calls[committed]
        self._check_identity(call, request_id, kind)
        self._replays[call_id] = committed
        return call

    def _check_identity(
        self, call: Reservation, request_id: str, kind: CallKind
    ) -> None:
        if call.kind != kind or call.request_id != request_id:
            raise BudgetError("同一 attempt 或逻辑请求不能变更身份或类别")

    def _require_no_pending(self) -> None:
        if any(c.status == CallStatus.RESERVED for c in self._calls.values()):
            raise BudgetError("须先结算当前串行调用")
        if any(outcome is None for _start, outcome in self._timings.values()):
            raise BudgetError("须先结算当前计时区间")

    def begin_timing(self, attempt_id: str) -> None:
        """开始无工具配额的有限计时区间；快照实时计时，禁止重叠执行。

        同ID不重开终态；只接受本账户记录的区间，不接受任意退款毫秒数。
        """
        self._require_running()
        if not isinstance(attempt_id, str) or not attempt_id:
            raise BudgetError("计时 attempt_id 须为非空字符串")
        if attempt_id in self._timings:
            return
        self._require_no_pending()
        self._time = self._sample()
        self._timings[attempt_id] = (self._time.elapsed_ms, None)

    def finish_timing(self, attempt_id: str, *, platform_failure: bool) -> None:
        """幂等结算已跟踪区间；明确平台失败退运行时间，其他归责照计。

        退款仅改变累计应计时间，不倒退原始单调采样；暂停仅允许失败退款。
        """
        if attempt_id not in self._timings or type(platform_failure) is not bool:
            raise BudgetError("不存在的区间或无效归责")
        started, outcome = self._timings[attempt_id]
        if outcome is not None:
            if outcome != platform_failure:
                raise BudgetError("不能改写计时结算")
            return
        if not platform_failure:
            self._require_running()
        sampled = self._sample()
        if platform_failure:
            sampled = replace(sampled, elapsed_ms=started)
        self._time = sampled
        self._timings[attempt_id] = (started, platform_failure)

    def commit(
        self, call_id: str, outcome: CallOutcome = CallOutcome.UNKNOWN, *, reason: str
    ) -> Reservation:
        """提交结算，玩家失败亦计费；未知结果默认计费并要求记录原因。

        同 ID 同归责和原因幂等；暂停、未知 ID、回滚后提交或改写结算报错。
        """
        self._require_running()
        if not isinstance(outcome, CallOutcome) or not isinstance(reason, str):
            raise BudgetError("结算须包含有效归责和原因")
        if not reason.strip():
            raise BudgetError("须记录结算原因")
        call = self._get(call_id)
        result = replace(
            call, status=CallStatus.COMMITTED, outcome=outcome, reason=reason
        )
        if call.status == CallStatus.ROLLED_BACK:
            raise BudgetError("已回滚调用不能提交")
        if call.status == CallStatus.COMMITTED and call != result:
            raise BudgetError("不能改写已有结算")
        if call.status == CallStatus.COMMITTED:
            return call
        self._time = self._sample()
        self._calls[call_id] = result
        self._committed[call.request_id] = call_id
        return result

    def _get(self, call_id: str) -> Reservation:
        if not isinstance(call_id, str):
            raise BudgetError("不存在的 call_id")
        canonical = self._replays.get(call_id, call_id)
        if canonical not in self._calls:
            raise BudgetError("不存在的 call_id")
        return self._calls[canonical]

    def rollback(self, call_id: str, *, reason: str) -> Reservation:
        """平台故障结算：退还预留次数及调用起点至当前的应计时间。

        暂停期间允许回滚；退避已冻结不重复退时。重复回滚不再退余额，
        已提交的调用不可任意补偿；调用边界负责确认平台归责。
        """
        if not isinstance(reason, str) or not reason.strip():
            raise BudgetError("须记录平台故障原因")
        call = self._get(call_id)
        if call.status == CallStatus.COMMITTED:
            raise BudgetError("已提交调用不能回滚")
        if call.status == CallStatus.ROLLED_BACK:
            if call.reason != reason:
                raise BudgetError("不能改写已有结算")
            return call
        sampled = self._sample()
        self._time = replace(sampled, elapsed_ms=call.started_ms)
        result = replace(call, status=CallStatus.ROLLED_BACK, reason=reason)
        self._calls[call_id] = result
        return result

    def suspend(self) -> None:
        """幂等暂停；记录暂停前时间，供应商退避不消耗选手预算。"""
        if not self._is_suspended:
            self._time = self._sample()
            self._is_suspended = True

    def resume(self) -> None:
        """幂等恢复；验证新单调读数但不累计暂停区间。"""
        if self._is_suspended:
            sampled = sample_clock(self._time, self._clock)
            self._time = replace(sampled, elapsed_ms=self._time.elapsed_ms)
            self._is_suspended = False


class OffTurnQueries:
    """一个选手在一局内共享的非本人回合查询账户（05 §3.2）。

    调用方每局每座位建立一次，并跨回合保留。独立账户不触碰任何人的
    回合时钟或16/2配额；仍复用同一预留/结算规则以支持平台退款。
    """

    def __init__(self) -> None:
        """建立10次局级查询配额；固定零时钟仅用于复用结算机制。"""
        self._budget = TurnBudget(
            _zero_clock,
            Budget(time_left_ms=1, queries_left=_OFF_TURN_QUERIES, submits_left=0),
        )

    def remaining(self) -> int:
        """返回非本人回合的局级剩余次数。"""
        return self._budget.snapshot().queries_left

    def reserve(self, call_id: str, *, request_id: str | None = None) -> Reservation:
        """预留非本人回合查询；耗尽或并行预留抛 BudgetError。"""
        return self._budget.reserve(call_id, CallKind.QUERY, request_id=request_id)

    def commit(
        self, call_id: str, outcome: CallOutcome = CallOutcome.UNKNOWN, *, reason: str
    ) -> Reservation:
        """提交查询归责与原因；玩家失败或未知同样计数。"""
        return self._budget.commit(call_id, outcome, reason=reason)

    def rollback(self, call_id: str, *, reason: str) -> Reservation:
        """平台故障退还局级次数；重复同 ID 不重复退还。"""
        return self._budget.rollback(call_id, reason=reason)


def _zero_clock() -> int:
    return 0
