"""最小串行 bot 驱动：可信身份、T11预算、T09观测接入真实T10。"""

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from pkddz.agents.bots.policy import Decision
from pkddz.core import Move, RulesConfig, classify, legal_moves, parse
from pkddz.engine import (
    Budget,
    BudgetExhaustedError,
    CallKind,
    CallOutcome,
    ExecutionContext,
    GameEngine,
    GameState,
    GameStatus,
    SubmissionResult,
    ToolCalled,
    TurnBudget,
    TurnResumed,
    TurnSuspended,
    apply,
    build_observation,
)
from pkddz.store import (
    GameCache,
    JsonObject,
    append_events,
    read_action_request,
    read_events,
    transaction,
    update_game_cache,
)

_TIME_MS = 120000
_QUERIES = 16
_SUBMITS = 2


@dataclass(frozen=True)
class BotClock:
    """可信比赛毫秒及 UTC 注入；wait 用于故障测试或真实边界等待。

    恢复时调用者按已持久化比赛时间建立时钟，排除停机时长。
    """

    now: Callable[[], int]
    utc: Callable[[], str]
    wait: Callable[[int], None]


@dataclass(frozen=True)
class _Attempt:
    call_id: str
    request_id: str
    started_ms: int
    state: GameState
    account: TurnBudget


def _settle(attempt: _Attempt, response: JsonObject) -> None:
    outcome = CallOutcome.PLAYER_FAILURE
    if response["ok"]:
        outcome = CallOutcome.SUCCESS
    attempt.account.commit(attempt.call_id, outcome, reason="bot submission")


class BotDriver:
    """一局串行驱动，不调度赛事、不调用模型；状态由真实 DB/fold 恢复。"""

    def __init__(
        self, connection: sqlite3.Connection, game_id: str, clock: BotClock
    ) -> None:
        """绑定已持久化局和可信时钟；不接收玩家自报的座位或预算。"""
        self._connection = connection
        self._game_id = game_id
        self._clock = clock
        self._paused_ms: int | None = None
        self._excluded_ms = 0
        self._turn_id: int | None = None
        self._attempt_number = 0
        self.budget = TurnBudget(clock.now)
        self.engine = GameEngine(connection, game_id, self.context)
        self._account(self.engine.state)
        if self.engine.state.status == GameStatus.SUSPENDED:
            self.budget.suspend()
            self._paused_ms = clock.now()

    def _game_time(self) -> int:
        now = self._clock.now()
        if self._paused_ms is not None:
            now = self._paused_ms
        return now - self._excluded_ms

    def _account(self, state: GameState) -> None:
        turn_id = None
        initial = Budget(
            time_left_ms=_TIME_MS, queries_left=_QUERIES, submits_left=_SUBMITS
        )
        if state.turn_open and state.turn is not None:
            turn_id = state.turn.payload.turn_id
            initial = self._remaining(state)
        if turn_id != self._turn_id or not state.turn_open:
            self.budget = TurnBudget(self._clock.now, initial)
            self._turn_id = turn_id

    def _remaining(self, state: GameState) -> Budget:
        turn = state.turn
        if turn is None:
            raise ValueError("恢复预算需要 TurnStarted")
        calls = [e for e in state.events if isinstance(e, ToolCalled)]
        current = [e for e in calls if e.payload.turn_id == turn.payload.turn_id]
        submits = sum(e.payload.tool == "submit_action" for e in current)
        queries = len(current) - submits
        elapsed = self._game_time() - turn.game_clock_ms
        if elapsed < 0:
            raise ValueError("恢复比赛时钟早于持久化回合")
        return Budget(
            time_left_ms=max(0, turn.payload.budget.time_left_ms - elapsed),
            queries_left=turn.payload.budget.queries_left - queries,
            submits_left=turn.payload.budget.submits_left - submits,
        )

    def context(self, state: GameState) -> ExecutionContext:
        """为引擎注入实时预算与故障归责；平台暂停不转换为 fault。"""
        self._account(state)
        budget = self.budget.snapshot()
        fault: Literal["timeout"] | None = None
        if budget.time_left_ms == 0:
            fault = "timeout"
        return ExecutionContext(
            ts=self._clock.utc(),
            game_clock_ms=self._game_time(),
            deadline_ms=self._game_time() + budget.time_left_ms,
            budget=budget,
            fault=fault,
        )

    def moves(self) -> tuple[Move, ...]:
        """只从 T09 本人观测构造动作；隐藏手牌不进入策略参数。"""
        state = self.engine.state
        if state.status != GameStatus.PLAYING:
            raise ValueError("暂停或终局不能决策")
        self._account(state)
        view = build_observation(state, state.next_seat, budget=self.budget.snapshot())
        rules = RulesConfig(**state.created.payload.rules_config.model_dump())
        previous = None
        if view["last_move"] is not None:
            previous = classify(parse(view["last_move"]["text"]), rules)
        return tuple(legal_moves(parse(view["my_hand"]), previous, rules))

    def suspend(self) -> None:
        """平台故障暂停真实状态和 T11 时钟，不判玩家负；重复暂停无作用。"""
        if self._paused_ms is not None:
            return
        if self.engine.state.status != GameStatus.PLAYING:
            raise ValueError("只有进行中的回合可暂停")
        self._account(self.engine.state)
        self._transition("TurnSuspended")
        self.budget.suspend()
        self._paused_ms = self._clock.now()

    def resume(self) -> None:
        """恢复同一回合并排除平台等待；重复恢复无作用。"""
        if self._paused_ms is None:
            return
        self._transition("TurnResumed")
        self._excluded_ms += self._clock.now() - self._paused_ms
        self._paused_ms = None
        self.budget.resume()

    def _transition(self, kind: str) -> None:
        state = self.engine.state
        if state.turn is None:
            raise ValueError("暂停/恢复需要开放回合")
        payload: dict[str, object] = {"turn_id": state.turn.payload.turn_id}
        model: type[TurnResumed] | type[TurnSuspended] = TurnResumed
        if kind == "TurnSuspended":
            model = TurnSuspended
            payload.update(cause="provider_error", detail="bot boundary platform pause")
        event = model.model_validate(
            {
                "type": kind,
                "game_id": self._game_id,
                "seq": len(state.events),
                "ts": self._clock.utc(),
                "game_clock_ms": self._game_time(),
                "payload": payload,
            }
        )
        updated = apply(state, event)
        with transaction(self._connection):
            append_events(
                self._connection, self._game_id, [event.model_dump(mode="json")]
            )
            update_game_cache(
                self._connection,
                self._game_id,
                GameCache.model_validate(
                    {
                        "status": updated.status.value,
                        "started_at": state.created.ts,
                        "finished_at": None,
                        "result": None,
                    }
                ),
            )
        self.engine.state = updated

    async def submit(self, decision: Decision, request_id: str) -> SubmissionResult:
        """可信当前座位提交；重复先走 T10 owner 检查，不再次扣 T11。"""
        state = self.engine.state
        if state.turn is None:
            raise ValueError("先 start 再提交")
        seat = state.next_seat
        turn_id = state.turn.payload.turn_id
        if read_action_request(self._connection, self._game_id, request_id) is not None:
            return await self.engine.submit(seat, turn_id, request_id, decision.text)
        self._account(state)
        attempt = self._reserve(request_id, state)
        if attempt is None:
            # 截止已经耗尽，仍须由真实 T10 context/fault 落冻结判罚事实。
            return await self.engine.submit(seat, turn_id, request_id, decision.text)
        try:
            self._clock.wait(decision.delay_ms)
            result = await self.engine.submit(seat, turn_id, request_id, decision.text)
            _settle(attempt, result.response)
        except (sqlite3.Error, OSError):
            self._platform_failure(attempt)
            raise
        return result

    def _reserve(self, request_id: str, state: GameState) -> _Attempt | None:
        self._attempt_number += 1
        call_id = f"bot-attempt-{self._attempt_number}"
        started_ms = self._clock.now()
        try:
            self.budget.reserve(call_id, CallKind.SUBMIT, request_id=request_id)
        except BudgetExhaustedError:
            if self.budget.snapshot().time_left_ms == 0:
                return None
            raise
        return _Attempt(call_id, request_id, started_ms, state, self.budget)

    def _platform_failure(self, attempt: _Attempt) -> None:
        # 只处理串行边界可证明的 SQLite/IO 失败，不把任意内部错误归责平台。
        # 证明读取本身失败时保留原异常，不作未经证实的退款。
        try:
            self._verified_failure(attempt)
        except (sqlite3.Error, OSError):
            return

    def _verified_failure(self, attempt: _Attempt) -> None:
        response = read_action_request(
            self._connection, self._game_id, attempt.request_id
        )
        if response is not None:
            # 持久提交成功后的边界异常：结算原 attempt，绝不盲目退款/重执行。
            _settle(attempt, response)
            self.engine = GameEngine(self._connection, self._game_id, self.context)
            self._account(self.engine.state)
            return
        before = [event.model_dump(mode="json") for event in attempt.state.events]
        if read_events(self._connection, self._game_id) != before:
            return
        attempt.account.rollback(attempt.call_id, reason="verified platform failure")
        self._excluded_ms += self._clock.now() - attempt.started_ms
        self.budget = attempt.account
        self._turn_id = None
        if attempt.state.turn is not None:
            self._turn_id = attempt.state.turn.payload.turn_id

    async def step(
        self, policy: Callable[[tuple[Move, ...]], Decision]
    ) -> SubmissionResult:
        """向策略仅传合法动作，以回合和本回合已记提交数构造稳定逻辑 ID。"""
        moves = self.moves()
        state = self.engine.state
        if state.turn is None:
            raise ValueError("先 start 再决策")
        used = _SUBMITS - self.budget.snapshot().submits_left
        request_id = f"bot-{state.turn.payload.turn_id}-{used}"
        return await self.submit(policy(moves), request_id)
