"""T-10 单局提交协调：可信准入、一次纠正、阵营判罚及原子事实落盘。"""

import asyncio
import logging
import sqlite3
from collections import deque
from collections.abc import Awaitable, Callable, Mapping
from typing import Literal

from pkddz.engine.budget import TurnBudget
from pkddz.engine.events import (
    ActionRejected,
    Event,
    Seat,
    ToolCalledPayload,
)
from pkddz.engine.play.game_context import (
    ExecutionContext,
    FaultCause,
    GameBoundaryError,
    Presentation,
    SubmissionResult,
    ToolCall,
)
from pkddz.engine.play.game_events import (
    EventBatch,
    _budget_forfeit,
    _failure,
    _owner,
    _require_playing,
    _submission_tool,
    _validate_seat,
    _validated_play,
    require_turn,
)
from pkddz.engine.play.game_rules import IllegalActionError
from pkddz.engine.play.game_store import load_state, persist
from pkddz.engine.state import GameState, GameStatus
from pkddz.store import ActionRequest, JsonObject, read_action_request, redact

_CORRECTIONS = 1
_REQUEST_LIMIT = 64
_EMPTY_PRESENTATION = Presentation()
_DETAIL_LIMIT = 200
_LOGGER = logging.getLogger(__name__)
type AfterCommit = Callable[[GameState, tuple[Event, ...]], Awaitable[None]]
type SuspendCause = Literal["provider_error", "manual", "budget_exhausted_tournament"]


def _attempts(state: GameState) -> int:
    turn_id = require_turn(state)
    failures = sum(
        isinstance(item, ActionRejected) and item.payload.turn_id == turn_id
        for item in state.events
    )
    return max(0, _CORRECTIONS + 1 - failures)


def _preflight(state: GameState, seat: Seat, turn_id: int) -> SubmissionResult | None:
    if state.status in (GameStatus.FINISHED, GameStatus.FORFEITED):
        return _failure("GAME_OVER", "本局已结束", 0)
    if state.status != GameStatus.PLAYING:
        raise GameBoundaryError("只有 PLAYING 可执行新调用，暂停仅允许幂等重放")
    current_turn = require_turn(state)
    if turn_id != current_turn:
        return _failure("STALE_TURN", "不是当前回合", _attempts(state))
    if seat != state.next_seat:
        return _failure("NOT_YOUR_TURN", "不是你的回合", 0)
    return None


class GameEngine:
    """单局事务协调；state 是全知缓存，玩家数据只走 observation 出口。"""

    def __init__(
        self,
        connection: sqlite3.Connection,
        game_id: str,
        snapshot: Callable[[GameState], ExecutionContext],
        *,
        after_commit: AfterCommit | None = None,
    ) -> None:
        """绑定已有局、真实存储连接与可信快照回调；坏事实直接抛异常。"""
        self._connection = connection
        self._game_id = game_id
        self._snapshot = snapshot
        self._lock = asyncio.Lock()
        self._tools_owner: object | None = None
        self._after_commit = after_commit
        self._pending: deque[tuple[GameState, tuple[Event, ...]]] = deque()
        self._notify_task: asyncio.Task[None] | None = None
        self._notifications: set[asyncio.Task[None]] = set()
        self.state = load_state(connection, game_id)

    def _commit(
        self, batch: EventBatch, *, request: ActionRequest | None = None
    ) -> GameState:
        if self._connection.in_transaction:
            raise GameBoundaryError("引擎提交不得嵌套尚未提交的外部事务")
        self.state = persist(
            self._connection, self.state, batch.events, request=request
        )
        # SQL 提交到入队/启动 task 零 await；SQLite 与 WS 不是跨资源原子事务。
        if batch.events and self._after_commit is not None:
            self._pending.append((self.state, tuple(batch.events)))
            if self._notify_task is None or self._notify_task.done():
                self._notify_task = asyncio.create_task(self._drain_loop())
                self._notifications.add(self._notify_task)
                self._notify_task.add_done_callback(self._notification_done)
        return self.state

    async def _drain_loop(self) -> None:
        while self._pending:
            state, events = self._pending.popleft()
            await self._dispatch_commit(state, events)

    async def _dispatch_commit(
        self, state: GameState, events: tuple[Event, ...]
    ) -> None:
        result = (
            await asyncio.gather(
                self._invoke_commit(state, events), return_exceptions=True
            )
        )[0]
        if isinstance(result, asyncio.CancelledError):
            raise result
        if isinstance(result, Exception):
            _LOGGER.error("Committed game notification failed")

    async def _invoke_commit(self, state: GameState, events: tuple[Event, ...]) -> None:
        if self._after_commit is not None:
            await self._after_commit(state, events)

    def _notification_done(self, task: asyncio.Task[None]) -> None:
        self._notifications.discard(task)
        if not task.cancelled() and task.exception() is not None:
            _LOGGER.error("Game notification task failed")

    async def drain_notifications(self) -> None:
        """退出所有引擎/工具锁后等待队列；取消等待者不取消已提交的通知。"""
        while self._notify_task is not None and not self._notify_task.done():
            await asyncio.shield(self._notify_task)

    def _require_lifecycle(self, turn_id: int) -> None:
        if load_state(self._connection, self._game_id) != self.state:
            raise GameBoundaryError("引擎事件前缀与数据库不一致")
        if type(turn_id) is not int or turn_id < 1:
            raise GameBoundaryError("生命周期需要有效回合号")
        if self.state.status not in (GameStatus.PLAYING, GameStatus.SUSPENDED):
            raise GameBoundaryError("生命周期需要活动回合")
        if require_turn(self.state) != turn_id:
            raise GameBoundaryError("生命周期不是当前回合")

    async def suspend(
        self, turn_id: int, cause: SuspendCause, detail: str
    ) -> GameState:
        """持久暂停当前回合；已有同回合暂停零写，detail 脱敏后至多200字符。"""
        async with self._lock:
            self._require_lifecycle(turn_id)
            if cause not in ("provider_error", "manual", "budget_exhausted_tournament"):
                raise GameBoundaryError("无效暂停原因")
            if not isinstance(detail, str):
                raise GameBoundaryError("暂停说明必须为文本")
            if self.state.status == GameStatus.SUSPENDED:
                return self.state
            batch = EventBatch(self.state, self._snapshot(self.state))
            batch.add(
                "TurnSuspended",
                {
                    "turn_id": turn_id,
                    "cause": cause,
                    "detail": str(redact(detail))[:_DETAIL_LIMIT],
                },
            )
            return self._commit(batch)

    async def resume(self, turn_id: int) -> GameState:
        """持久恢复当前暂停；同回合 PLAYING 幂等零写，不改预算。"""
        async with self._lock:
            self._require_lifecycle(turn_id)
            if self.state.status == GameStatus.PLAYING:
                return self.state
            batch = EventBatch(self.state, self._snapshot(self.state))
            batch.add("TurnResumed", {"turn_id": turn_id})
            return self._commit(batch)

    async def fault(self, turn_id: int, seat: Seat, cause: FaultCause) -> GameState:
        """仅判罚 PLAYING 的当前责任座位；非法身份/原因一律领域拒绝。"""
        async with self._lock:
            self._require_lifecycle(turn_id)
            _validate_seat(seat)
            if self.state.status != GameStatus.PLAYING or seat != self.state.next_seat:
                raise GameBoundaryError("判罚需要当前活动座位")
            if cause not in ("timeout", "tool_budget", "no_submit"):
                raise GameBoundaryError("无效判罚原因")
            batch = EventBatch(self.state, self._snapshot(self.state))
            batch.forfeit(seat, cause)
            return self._commit(batch)

    @property
    def game_id(self) -> str:
        """返回引擎固定局身份，供可信工具边界核验。"""
        return self._game_id

    @property
    def connection(self) -> sqlite3.Connection:
        """返回固定真实连接对象；事件内容相同不能替代连接身份。"""
        return self._connection

    def claim_runtime(self, owner: object) -> None:
        """Q022：每个引擎实例只允许一个工具运行时，同 owner 重复声明幂等。"""
        if owner is None:
            raise GameBoundaryError("工具运行时 owner 不得为空")
        if self._tools_owner is not None and self._tools_owner is not owner:
            raise GameBoundaryError("引擎已经绑定另一工具运行时")
        self._tools_owner = owner

    def context_account(self, state: GameState | None = None) -> TurnBudget | None:
        """Q022：仅开放回合读取只读账户见证，不触发关闭态快照建新账户。"""
        target = state
        if target is None:
            target = self.state
        if target.turn is None or not target.turn_open:
            return None
        account = self._snapshot(target).account
        if account is not None and not isinstance(account, TurnBudget):
            raise GameBoundaryError("可信账户见证必须是 TurnBudget")
        return account

    async def start(self) -> GameState:
        """从 DEALT 开始首回合；已有开放回合则返回真实恢复状态。"""
        async with self._lock:
            self.state = load_state(self._connection, self._game_id)
            if self.state.status == GameStatus.PLAYING and self.state.turn_open:
                return self.state
            if self.state.status != GameStatus.DEALT:
                raise GameBoundaryError("start 需要已发牌的 DEALT 状态")
            batch = EventBatch(self.state, self._snapshot(self.state))
            batch.start_turn()
            return self._commit(batch)

    async def submit(
        self,
        seat: Seat,
        turn_id: int,
        request_id: str,
        text: str,
        *,
        presentation: Presentation = _EMPTY_PRESENTATION,
    ) -> SubmissionResult:
        """按可信座位提交；原 owner 重放优先于过期/终局/暂停，预检不落事件。"""
        _validate_seat(seat)
        if not isinstance(request_id, str) or len(request_id) > _REQUEST_LIMIT:
            raise GameBoundaryError("工具边界必须验证 request_id 为至多 64 字符")
        async with self._lock:
            self.state = load_state(self._connection, self._game_id)
            previous = self._replay(seat, request_id)
            if previous is not None:
                return previous
            rejected = _preflight(self.state, seat, turn_id)
            if rejected is not None:
                return rejected
            return self._execute(seat, request_id, text, presentation)

    def _replay(self, seat: Seat, request_id: str) -> SubmissionResult | None:
        response = read_action_request(self._connection, self._game_id, request_id)
        if response is None:
            return None
        if _owner(self.state, request_id) != seat:
            return _failure("NOT_YOUR_TURN", "请求不属于该座位", 0)
        return SubmissionResult(response=response, duplicate=True)

    def _execute(
        self, seat: Seat, request_id: str, text: str, presentation: Presentation
    ) -> SubmissionResult:
        batch = EventBatch(self.state, self._snapshot(self.state))
        payload: JsonObject = {
            "turn_id": require_turn(self.state),
            "seat": int(seat),
            "request_id": request_id,
        }
        response = self._outcome(batch, payload, text, presentation)
        request = ActionRequest(request_id=request_id, response=response)
        self._commit(batch, request=request)
        return SubmissionResult(response=response)

    def _outcome(
        self,
        batch: EventBatch,
        payload: JsonObject,
        text: str,
        presentation: Presentation,
    ) -> JsonObject:
        if batch.context.fault is not None:
            _submission_tool(batch, payload, text, presentation, ok=False)
            return _budget_forfeit(batch)
        try:
            accepted = _validated_play(batch.state, payload, text, presentation)
        except IllegalActionError as error:
            _submission_tool(batch, payload, text, presentation, ok=False)
            return self._reject(batch, payload, text, error)
        _submission_tool(batch, payload, text, presentation, ok=True)
        batch.add("ActionPlayed", accepted)
        game_over = batch.state.hands is not None and not all(batch.state.hands)
        if game_over:
            batch.finish()
        else:
            batch.context = self._snapshot(batch.state)
            batch.start_turn()
        return {"ok": True, "move": accepted["move"], "game_over": game_over}

    def _reject(
        self,
        batch: EventBatch,
        payload: JsonObject,
        text: str,
        error: IllegalActionError,
    ) -> JsonObject:
        attempts = max(0, _attempts(batch.state) - 1)
        response = _failure(error.code, str(error), attempts).response
        batch.add(
            "ActionRejected",
            {
                **payload,
                "raw": text,
                "reason_code": error.code,
                "message": str(error),
                "attempts_left": attempts,
            },
        )
        if attempts == 0:
            batch.forfeit(batch.state.next_seat, "illegal_twice")
        return response

    async def record_input_failure(self, call: ToolCall) -> GameState:
        """Q022/R1：写引擎权威输入失败封套，不记动作/缓存或扣规则非法机会。"""
        _validate_seat(call.seat)
        if call.tool != "submit_action" or call.ok is not False:
            raise GameBoundaryError("仅接受失败的提交参数调用事实")
        async with self._lock:
            self.state = load_state(self._connection, self._game_id)
            _require_playing(self.state)
            if call.seat != self.state.next_seat:
                raise GameBoundaryError("提交参数失败只允许当前本人")
            batch = EventBatch(self.state, self._snapshot(self.state))
            batch.tool(
                ToolCalledPayload(
                    turn_id=require_turn(self.state),
                    seat=call.seat,
                    tool=call.tool,
                    args={
                        "failure_kind": "input_validation",
                        "request_id": _input_request_id(call),
                        "input": call.args,
                    },
                    ok=False,
                    ms=call.ms,
                )
            )
            if batch.context.fault is not None:
                batch.forfeit(self.state.next_seat, batch.context.fault)
            return self._commit(batch)

    async def tool_called(self, call: ToolCall) -> GameState:
        """记录查询及预算判罚；提交事实只走 submit/record_input_failure。"""
        _validate_seat(call.seat)
        if call.tool == "submit_action":
            raise GameBoundaryError("提交事件必须由 submit 原子记录")
        async with self._lock:
            self.state = load_state(self._connection, self._game_id)
            _require_playing(self.state)
            batch = EventBatch(self.state, self._snapshot(self.state))
            if batch.context.fault is not None and call.seat != self.state.next_seat:
                raise GameBoundaryError("非本回合查询不能判罚当前回合")
            batch.tool(
                ToolCalledPayload(
                    turn_id=require_turn(self.state),
                    seat=call.seat,
                    tool=call.tool,
                    args=call.args,
                    ok=call.ok,
                    ms=call.ms,
                )
            )
            if batch.context.fault is not None:
                batch.forfeit(self.state.next_seat, batch.context.fault)
            return self._commit(batch)


def _input_request_id(call: ToolCall) -> str | None:
    if not isinstance(call.args, Mapping):
        return None
    value = call.args.get("request_id")
    if not isinstance(value, str) or not value:
        return None
    if len(value) > _REQUEST_LIMIT or redact(value) != value:
        return None
    return value
