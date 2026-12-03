"""agents 统一玩家工具入口：可信会话绑定身份，单一局锁串行准入和预算结算。"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass, field
from uuid import uuid4

from pkddz.agents.audit.agent_errors import safe_boundary
from pkddz.agents.tooling.tool_accounts import (
    check_input_owner,
    restore_input_failures,
    restore_off_turn,
)
from pkddz.agents.tooling.tool_input import (
    ContentFilter,
    KnownInputFailureError,
    ToolInputError,
    arguments,
    identity,
    parameters,
)
from pkddz.agents.tooling.tool_input import filtered as _filtered
from pkddz.agents.tooling.tool_models import (
    TOOL_DEFINITIONS,
    GetCardCounterArgs,
    GetCardCounterResult,
    GetObservationArgs,
    GetRulesArgs,
    GetRulesResult,
    ListLegalActionsArgs,
    ListLegalActionsResult,
    Observation,
    SubmitActionArgs,
    SubmitActionFailure,
    SubmitActionResult,
    SubmitActionSuccess,
    ToolDefinition,
    ToolModel,
    ToolResult,
)
from pkddz.agents.tooling.tool_queries import (
    counter_result,
    legal_actions_result,
    rules_result,
)
from pkddz.agents.tooling.tool_runtime import BudgetProvider, ToolRuntime
from pkddz.engine import (
    CallKind,
    CallOutcome,
    CallStatus,
    Event,
    GameBoundaryError,
    GameEngine,
    GameStatus,
    OffTurnQueries,
    Presentation,
    Seat,
    SubmissionResult,
    ToolCall,
    ToolCalledPayload,
    TurnBudget,
    build_observation,
)
from pkddz.store import JsonObject, read_action_request, read_events

__all__ = [
    "TOOL_DEFINITIONS",
    "GetCardCounterArgs",
    "GetCardCounterResult",
    "GetObservationArgs",
    "GetRulesArgs",
    "GetRulesResult",
    "ListLegalActionsArgs",
    "ListLegalActionsResult",
    "Observation",
    "PlayerSession",
    "PlayerTools",
    "SubmitActionArgs",
    "SubmitActionFailure",
    "SubmitActionResult",
    "SubmitActionSuccess",
    "ToolDefinition",
    "ToolInputError",
    "basic_content_filter",
    "dispatch",
]

_SENSITIVE_WORDS = re.compile("傻逼|傻叉|fuck", re.IGNORECASE)


def basic_content_filter(text: str) -> str:
    """基础敏感词遮盖入口；可信组装层可注入更完整的过滤器。"""
    return _SENSITIVE_WORDS.sub("***", text)


@dataclass(frozen=True)
class PlayerSession:
    """可信认证边界建立的局/座位绑定；不能从工具参数选择身份或免计费。"""

    game_id: str
    seat: Seat
    tools: PlayerTools = field(repr=False, compare=False)

    def __post_init__(self) -> None:
        """拒绝非可信 Seat 和跨局组装；凭证校验属于 HTTP/MCP 认证层。"""
        if not isinstance(self.seat, Seat) or self.game_id != self.tools.game_id:
            raise GameBoundaryError("会话必须绑定可信局和 Seat")

    async def dispatch(self, name: str, args: Mapping[str, object]) -> JsonObject:
        """独立工具入口，自行预留/结算；不接受外部免计费开关。"""
        return await self.tools.dispatch(self, name, args)

    def observation(self) -> Observation:
        """回合首消息的完整观测；可信上层组装消息，不构成玩家查询调用。"""
        return self.tools.observation(self)


@dataclass(frozen=True)
class _Attempt:
    account: TurnBudget | OffTurnQueries
    call_id: str
    request_id: str
    before: tuple[Event, ...]


def _submission(result: SubmissionResult) -> ToolResult:
    response = dict(result.response)
    if result.duplicate:
        response["duplicate"] = True
    return SubmitActionResult.model_validate(response).root


class PlayerTools(ToolRuntime):
    """每局唯一工具运行时，以引擎 claim、连接和账户见证核验实际绑定。"""

    def __init__(
        self,
        connection: sqlite3.Connection,
        engine: GameEngine,
        budget_for: BudgetProvider,
        *,
        content_filter: ContentFilter = basic_content_filter,
        secrets: tuple[str, ...] = (),
    ) -> None:
        """绑定真实引擎、同一存储连接和可信当前回合账户提供者。"""
        super().__init__(connection, engine, budget_for)
        self._filter = content_filter
        self.secrets = secrets
        self._off_turn = restore_off_turn(engine.state)
        self._input_failures = restore_input_failures(engine.state, connection)
        engine.claim_runtime(self)

    def session(self, seat: Seat) -> PlayerSession:
        """由可信认证结果建立固定座位会话；不处理玩家自报身份。"""
        return PlayerSession(self.game_id, seat, self)

    def turn_budget(self) -> TurnBudget:
        """返回唯一当前回合账户，供可信适配器共享，不从事件初始快照猜余额。"""
        return self.budget()

    def off_turn_queries(self, session: PlayerSession) -> OffTurnQueries:
        """返回该可信座位每局共享的10次账户，不能按会话重建而刷新额度。"""
        self._authorize(session)
        return self._off_turn[session.seat]

    def _authorize(self, session: PlayerSession) -> None:
        self.validate()
        if session.tools is not self or session.game_id != self.game_id:
            raise GameBoundaryError("会话不属于该工具运行时")

    def observation(self, session: PlayerSession) -> Observation:
        """仅用 T09 玩家出口与 T11 实时余额构造完整首消息观测。"""
        self._authorize(session)
        return Observation.model_validate(
            build_observation(
                self.engine.state, session.seat, budget=self.turn_budget().snapshot()
            )
        )

    async def dispatch(
        self, session: PlayerSession, name: str, args: Mapping[str, object]
    ) -> JsonObject:
        """独立入口；预检/重放不收费，真正执行恰好一次预算结算。"""
        return await safe_boundary(
            lambda: self._dispatch(session, name, args), self.secrets
        )

    async def _dispatch(
        self, session: PlayerSession, name: str, args: Mapping[str, object]
    ) -> JsonObject:
        self._authorize(session)
        async with self.acquire_lock():
            definition = _definition(name)
            if name == "submit_action":
                previous = await self._preflight(session, args)
                if previous is not None:
                    return previous.model_dump(mode="json")
            self._require_running()
            attempt = self._reserve(session, definition, args)
            return await self._run(session, definition, args, attempt)

    def _require_running(self) -> None:
        state = self.engine.state
        if state.status != GameStatus.PLAYING or not state.turn_open:
            raise GameBoundaryError("新工具调用需要未暂停的开放回合")

    async def _preflight(
        self, session: PlayerSession, args: Mapping[str, object]
    ) -> ToolResult | None:
        submitted = identity(args, self.secrets)
        state = self.engine.state
        request_id = args.get("request_id")
        if isinstance(request_id, str):
            cached = read_action_request(self._connection, self.game_id, request_id)
            if cached is not None:
                return _submission(
                    await self.engine.submit(session.seat, 0, request_id, "")
                )
            check_input_owner(self._input_failures, session.seat, request_id)
        if submitted is None:
            self._require_running()
            if session.seat != state.next_seat:
                raise ToolInputError("非本人提交缺少有效的请求身份")
            return None
        is_invalid_turn = (
            state.turn is None or submitted.turn_id != state.turn.payload.turn_id
        )
        if (
            state.status != GameStatus.PLAYING
            or is_invalid_turn
            or session.seat != state.next_seat
        ):
            return _submission(
                await self.engine.submit(
                    session.seat, submitted.turn_id, submitted.request_id, ""
                )
            )
        return None

    def _reserve(
        self,
        session: PlayerSession,
        definition: ToolDefinition,
        args: Mapping[str, object],
    ) -> _Attempt:
        call_id = uuid4().hex
        request_id = f"query:{call_id}"
        account: TurnBudget | OffTurnQueries = self._off_turn[session.seat]
        if session.seat == self.engine.state.next_seat:
            account = self.turn_budget()
        if definition.name == "submit_action":
            submitted = identity(args, self.secrets)
            if submitted is not None:
                request_id = f"submit:{submitted.request_id}"
            reserved = self.turn_budget().reserve(
                call_id, CallKind.SUBMIT, request_id=request_id
            )
            if reserved.status == CallStatus.COMMITTED:
                raise GameBoundaryError("已结算但无持久响应的未知执行不能再次执行")
        elif isinstance(account, TurnBudget):
            account.reserve(call_id, CallKind.QUERY, request_id=request_id)
        else:
            account.reserve(call_id, request_id=request_id)
        return _Attempt(account, call_id, request_id, self.engine.state.events)

    async def _run(
        self,
        session: PlayerSession,
        definition: ToolDefinition,
        args: Mapping[str, object],
        attempt: _Attempt,
    ) -> JsonObject:
        outcome = CallOutcome.UNKNOWN
        reason = "工具执行结果未知"
        is_refunded = False
        try:
            result = await self._execute(session, definition, args)
            outcome = CallOutcome.SUCCESS
            if isinstance(result, SubmitActionFailure):
                outcome = CallOutcome.PLAYER_FAILURE
            reason = "工具已执行"
            return result.model_dump(mode="json")
        except KnownInputFailureError:
            outcome = CallOutcome.PLAYER_FAILURE
            reason = "工具参数校验失败"
            raise
        except (sqlite3.Error, OSError):
            is_refunded = self._refund_verified(attempt)
            raise
        finally:
            if not is_refunded:
                attempt.account.commit(attempt.call_id, outcome, reason=reason)

    def _refund_verified(self, attempt: _Attempt) -> bool:
        # Q015：只在真实存储证明没有任何事实/响应时退款，未知状态保守计费。
        events = read_events(self._connection, self.game_id)
        previous = [event.model_dump(mode="json") for event in attempt.before]
        if events == previous:
            attempt.account.rollback(
                attempt.call_id, reason="已验证无持久副作用的平台故障"
            )
            return True
        return False

    async def _execute(
        self,
        session: PlayerSession,
        definition: ToolDefinition,
        args: Mapping[str, object],
    ) -> ToolResult:
        data = arguments(args, self.secrets)
        validated = parameters(definition, data)
        if validated is None:
            await self._record_query(session, definition.name, data.safe, is_ok=False)
            self._remember_failure(definition.name)
            raise KnownInputFailureError()
        if isinstance(validated, SubmitActionArgs):
            return await self._submit(session, validated)
        result = self._query(session, validated)
        await self._record_query(session, definition.name, args, is_ok=True)
        return result

    def _remember_failure(self, name: str) -> None:
        if name == "submit_action":
            self._input_failures = restore_input_failures(
                self.engine.state, self._connection
            )

    def _query(self, session: PlayerSession, parameters: ToolModel) -> ToolResult:
        config = self.engine.state.created.payload
        if isinstance(parameters, GetRulesArgs):
            return rules_result(config.rules_version, config.rules_config)
        observed = self.observation(session)
        if isinstance(parameters, GetObservationArgs):
            return observed
        if isinstance(parameters, ListLegalActionsArgs):
            return legal_actions_result(observed, config.rules_config, parameters)
        return counter_result(observed)

    async def _record_query(
        self,
        session: PlayerSession,
        name: str,
        args: Mapping[str, object],
        *,
        is_ok: bool,
    ) -> None:
        payload = ToolCalledPayload.model_validate(
            {
                "turn_id": self.observation(session).turn_id,
                "seat": session.seat,
                "tool": name,
                "args": arguments(args, self.secrets).safe,
                "ok": is_ok,
                "ms": 0,
            }
        )
        call = ToolCall(
            session.seat, name, payload.model_dump(mode="json")["args"], is_ok, 0
        )
        if name == "submit_action":
            await self.engine.record_input_failure(call)
        else:
            await self.engine.tool_called(call)

    async def _submit(
        self, session: PlayerSession, args: SubmitActionArgs
    ) -> ToolResult:
        presentation = Presentation(
            taunt=_filtered(args.taunt, self._filter),
            emotion=args.emotion,
            reason=_filtered(args.reason, self._filter),
        )
        return _submission(
            await self.engine.submit(
                session.seat,
                args.turn_id,
                args.request_id,
                args.cards,
                presentation=presentation,
            )
        )


def _definition(name: str) -> ToolDefinition:
    for definition in TOOL_DEFINITIONS:
        if definition.name == name:
            return definition
    raise ToolInputError("未知玩家工具")


async def dispatch(
    session: PlayerSession, name: str, args: Mapping[str, object]
) -> JsonObject:
    """与进程内、HTTP、MCP 共用的独立玩家工具分派入口。"""
    return await session.dispatch(name, args)
