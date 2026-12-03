"""T20 脚本供应商与窄测试边界，使用真实 T10/T11/fold/SQLite。"""

import asyncio
from collections import deque
from dataclasses import asdict
from decimal import Decimal

from pydantic import TypeAdapter

from pkddz.agents.audit.agent_cost import TokenPrice, Usage
from pkddz.agents.audit.agent_logging import AuditConfig
from pkddz.agents.runtime.agent_calls import ModelSettings
from pkddz.agents.runtime.agent_clock import TurnRuntime
from pkddz.agents.runtime.agent_types import (
    AgentIdentity,
    ProviderResponse,
    RetryPolicy,
    ToolInvocation,
    ToolResult,
)
from pkddz.agents.runtime.base import BaseAgent, DriverPolicy
from pkddz.core import RulesConfig
from pkddz.engine import (
    CallOutcome,
    Event,
    ExecutionContext,
    GameEngine,
    GameStatus,
    Presentation,
    Seat,
    ToolCall,
    build_observation,
)
from pkddz.store import (
    GameCache,
    GameRecord,
    append_events,
    create_game,
    open_database,
    read_action_request,
    read_events,
    update_game_cache,
)

EVENT = TypeAdapter(Event)
TS = "2026-11-28T00:00:00Z"
PRICE = TokenPrice(Decimal("2"), Decimal("8"), Decimal("0.5"))
DEFAULT_USAGE = Usage(100, 20, 10)


class Clock:
    """单调可变假时钟。"""

    def __init__(self):
        """从零开始独立假时钟。"""
        self.now = 0
        self.delays = []
        self.snapshots = []
        self.budget = None

    def __call__(self):
        """返回毫秒，不读取真实时钟。"""
        return self.now

    async def wait(self, milliseconds):
        """假退避中验证真实账户暂停。"""
        self.delays.append(milliseconds)
        before = self.budget.snapshot()
        self.now += milliseconds
        self.snapshots.append((before, self.budget.snapshot()))


class ScriptProvider:
    """每个脚本项为 (耗时, 响应或异常)，绝不发网络请求。"""

    def __init__(self, clock, script):
        """保存每个测试独立的脚本队列。"""
        self.clock = clock
        self.script = deque(script)
        self.requests = []

    async def complete(self, request):
        """执行一次脚本尝试。"""
        self.requests.append(request)
        milliseconds, outcome = self.script.popleft()
        self.clock.now += milliseconds
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


class BlockingProvider:
    """用 asyncio.Event 验证取消，无真实 sleep。"""

    def __init__(self, clock):
        """建立可控等待门。"""
        self.clock = clock
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.was_cancelled = False

    async def complete(self, request):
        """等候显式释放或取消。"""
        self.entered.set()
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.was_cancelled = True
            self.clock.now += 40
            raise
        raise RuntimeError(f"unexpected release {request.attempt_id}")


def raw_event(game_id, kind, payload, sequence):
    return EVENT.validate_python(
        {
            "game_id": game_id,
            "seq": sequence,
            "type": kind,
            "ts": TS,
            "game_clock_ms": 0,
            "payload": payload,
        }
    ).model_dump(mode="json")


def seed_game(connection, game_id):
    create_game(
        connection,
        GameRecord(
            id=game_id,
            track_id="synthetic",
            deal_id="deal",
            perm_idx=0,
            seat_map={"0": "agent0", "1": "agent1", "2": "agent2"},
        ),
    )
    created = {
        "deal_id": "deal",
        "dealset_id": "set",
        "perm_idx": 0,
        "seat_map": {"0": "agent0", "1": "agent1", "2": "agent2"},
        "rules_version": "r1",
        "rules_config": asdict(RulesConfig()),
        "prompt_version": "injected-test",
    }
    dealt = {
        "hands": [list(range(20)), list(range(20, 37)), list(range(37, 54))],
        "bottom": [17, 18, 19],
        "landlord_seat": 0,
    }
    append_events(
        connection,
        game_id,
        [
            raw_event(game_id, "GameCreated", created, 0),
            raw_event(game_id, "Dealt", dealt, 1),
        ],
    )


class EngineBoundary:
    """仅测试中的两工具桥接，不是 T17 dispatch/PlayerSession 的替代实现。"""

    def __init__(self, connection, identity, runtime):
        """绑定真实存储和固定座位。"""
        self.connection = connection
        self.identity = identity
        self.runtime = runtime
        self.cause = None
        self.calls = []
        self.faults = []
        self.suspensions = []
        self.resumptions = 0
        self.script = deque()
        self.engine = GameEngine(connection, identity.game_id, self.context)

    def context(self, state):
        """实时真实 T11 快照注入 T10，不用固定预算掩盖超时。"""
        budget = self.runtime.budget.snapshot()
        cause = self.cause
        if budget.time_left_ms == 0:
            cause = "timeout"
        return ExecutionContext(
            ts=TS,
            game_clock_ms=len(state.events),
            deadline_ms=120000,
            budget=budget,
            fault=cause,
        )

    async def prepare(self, call):
        """只在真实持久缓存存在时走 T10 重放，避免再次执行或扣预算。"""
        if call.name != "submit_action":
            return None
        request_id = call.arguments["request_id"]
        cached = read_action_request(self.connection, self.identity.game_id, request_id)
        if cached is None:
            return None
        result = await self.engine.submit(
            self.identity.seat,
            call.arguments["turn_id"],
            request_id,
            call.arguments["cards"],
        )
        assert result.duplicate
        return self.result(result.response)

    async def dispatch(self, call):
        """只桥接本卡脚本需要的两个既有工具，不复制规则和预算实现。"""
        self.calls.append(call)
        if self.script:
            action = self.script.popleft()
            return await action(call)
        if call.name == "submit_action":
            args = call.arguments
            result = await self.engine.submit(
                self.identity.seat,
                args["turn_id"],
                args["request_id"],
                args["cards"],
                presentation=Presentation(
                    taunt=args.get("taunt"),
                    reason=args.get("reason"),
                    emotion=args.get("emotion"),
                ),
            )
            return self.result(result.response)
        assert call.name == "get_observation"
        await self.engine.tool_called(
            ToolCall(self.identity.seat, call.name, {}, ok=True, ms=0)
        )
        observation = build_observation(
            self.engine.state, self.identity.seat, budget=self.runtime.budget.snapshot()
        )
        return ToolResult(dict(observation))

    def result(self, response):
        """生命周期只从真实引擎状态判断，首次非法保留纠正机会。"""
        outcome = CallOutcome.PLAYER_FAILURE
        accepted = response.get("ok") is True
        if accepted:
            outcome = CallOutcome.SUCCESS
        terminal = self.engine.state.status in (
            GameStatus.FINISHED,
            GameStatus.FORFEITED,
        )
        return ToolResult(response, outcome, accepted, terminal)

    async def fault(self, fault):
        """冻结 T10 ExecutionContext.fault -> tool_called -> GameForfeited。"""
        self.faults.append(fault.cause)
        self.cause = fault.cause
        await self.engine.tool_called(
            ToolCall(self.identity.seat, "get_observation", {}, ok=False, ms=0)
        )

    async def suspend(self, detail, *, cause):
        """将已有事件真正写入 SQLite 并由真实 fold 验证。"""
        state = self.engine.state
        if state.turn.payload.turn_id != self.runtime.turn_id or not state.turn_open:
            return
        self.suspensions.append(detail)
        self._event(
            "TurnSuspended",
            {
                "turn_id": self.runtime.turn_id,
                "cause": cause,
                "detail": detail,
            },
        )

    async def resume(self):
        """真正持久恢复同一回合。"""
        if self.engine.state.status != GameStatus.SUSPENDED:
            return
        self.resumptions += 1
        self._event("TurnResumed", {"turn_id": self.runtime.turn_id})

    def _event(self, kind, payload):
        state = self.engine.state
        event = raw_event(self.identity.game_id, kind, payload, len(state.events))
        event["game_clock_ms"] = len(state.events)
        append_events(self.connection, self.identity.game_id, [event])
        self.engine = GameEngine(self.connection, self.identity.game_id, self.context)
        update_game_cache(
            self.connection,
            self.identity.game_id,
            GameCache(status=self.engine.state.status.value),
        )


def submit(cards="3", **arguments):
    return ToolInvocation("submit-call", "submit_action", {"cards": cards, **arguments})


def response(*calls, text="", usage=DEFAULT_USAGE, raw=None):
    if raw is None:
        raw = {"synthetic": True}
    return ProviderResponse(text, tuple(calls), usage, raw)


class Harness:
    """可变集成夹具，一局一座位，真实 SQLite。"""

    def __init__(self, path, script, *, initial=None, game_id="game", secrets=()):
        """所有价格、凭证和供应商内容均为合成值。"""
        self.clock = Clock()
        self.runtime = TurnRuntime(1, self.clock, initial)
        self.clock.budget = self.runtime.budget
        self.connection = open_database(path)
        seed_game(self.connection, game_id)
        self.identity = AgentIdentity(game_id, Seat.LANDLORD, "agent0", "test-model")
        self.boundary = EngineBoundary(self.connection, self.identity, self.runtime)
        self.provider = ScriptProvider(self.clock, script)
        self.settings = ModelSettings(
            {"reasoning_effort": "synthetic"},
            ({"name": "submit_action"},),
            ({"role": "system", "content": "T19 injected synthetic prompt"},),
        )
        audit = AuditConfig(self.connection, self.identity, PRICE, timestamp, secrets)
        self.agent = BaseAgent(self.provider, self.boundary, audit, self.settings)
        self.policy = DriverPolicy(RetryPolicy(3, 100, 150), self.clock.wait)

    async def start(self):
        """真实开始回合，由唯一 T09 出口组装观测。"""
        await self.boundary.engine.start()
        return self.observation()

    def observation(self):
        """构造当前本人观测，不传全知对象。"""
        return dict(
            build_observation(
                self.boundary.engine.state,
                self.identity.seat,
                budget=self.runtime.budget.snapshot(),
            )
        )

    async def run(self):
        """启动并执行一个完整驱动回合。"""
        observation = await self.start()
        return await self.agent.run_turn(self.runtime, observation, self.policy)

    def events(self):
        """重读落盘事件，不以本地列表冒充持久事实。"""
        return read_events(self.connection, self.identity.game_id)


def timestamp():
    return TS
