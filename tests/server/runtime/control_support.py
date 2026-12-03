"""B2 真实 BaseAgent/B1/SQLite 装配；只注入供应商、时钟与受控等待门。"""

import asyncio
from collections import deque

from tests.agents.runtime.base_fixtures import DEFAULT_USAGE, PRICE
from tests.server.runtime.runtime_support import RuntimeHarness, utc

from pkddz.agents import (
    AgentIdentity,
    AuditConfig,
    BaseAgent,
    DriverPolicy,
    ModelSettings,
    ProviderResponse,
    RetryPolicy,
    ToolInvocation,
)
from pkddz.engine import Seat
from pkddz.server import RuntimeController
from pkddz.store import read_events


def response(*calls, usage=DEFAULT_USAGE):
    return ProviderResponse(calls=tuple(calls), usage=usage, raw={"offline": True})


def submit(cards="3", **arguments):
    return ToolInvocation("submit", "submit_action", {"cards": cards, **arguments})


class ProviderGate:
    """用有限事件门控制一次供应商调用；吞取消仅限显式测试。"""

    def __init__(self, *, swallow=False, result=None):
        """门始终可自然释放；不使用真实 sleep、线程或 Task 私有接口。"""
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.cancelled = asyncio.Event()
        self.swallow = swallow
        self.result = result

    async def __call__(self, request):
        """只控制假供应商时点，真实 BaseAgent 与审计继续执行。"""
        del request
        self.entered.set()
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.cancelled.set()
            if not self.swallow:
                raise
            await self.release.wait()
        if self.result is None:
            return response(submit())
        return self.result


class ScriptProvider:
    """脚本完成原生模型尝试；不替代 BaseAgent 或生产工具桥。"""

    def __init__(self, script=()):
        """每实例独立请求/脚本/退出门，并可见证外部所有权不被关闭。"""
        self.script = deque(script)
        self.requests = []
        self.block = ProviderGate()
        self.closed = False
        self.on_request = None

    async def complete(self, request):
        """记录完整真实 ProviderRequest，然后执行脚本中的响应/异常/门。"""
        self.requests.append(request)
        if self.on_request is not None:
            self.on_request(request)
        if not self.script:
            return await self.block(request)
        step = self.script.popleft()
        if isinstance(step, BaseException):
            raise step
        if callable(step):
            return await step(request)
        return step

    async def close(self):
        """只供测试断言：controller 绝不调用借用供应商的 close。"""
        self.closed = True


class BackoffGate:
    """注入退避等待；假时钟推进与取消均可确定控制。"""

    def __init__(self):
        """保存延迟并用事件门观察退避暂停。"""
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.delays = []

    async def wait(self, milliseconds):
        """阻塞在明确门上，不调用真实计时等待。"""
        self.delays.append(milliseconds)
        self.entered.set()
        await self.release.wait()


class MinimalProvider(ScriptProvider):
    """仅用本席公开观测给出一张牌/过牌的假模型，真实 BaseAgent 驱动整局。"""

    async def complete(self, request):
        """模型输出工具请求，绝不直接调用引擎/工具或读取其它手牌。"""
        self.requests.append(request)
        observation = request.messages[-1]["observation"]
        cards = "PASS"
        if observation["must_lead"]:
            cards = observation["my_hand"][0]
        return response(submit(cards))


async def immediate_wait(milliseconds):
    del milliseconds


async def joined(task):
    await asyncio.wait({task})
    return False


class ControlHarness(RuntimeHarness):
    """正式 RefereeResources.control 委托 controller；复用原 app 唯一 hub。"""

    def __init__(self, tmp_path, *, events=None, policy=None, stop=None):
        """不重建 app/hub；provider、agent 与 gate 各按 game/seat 懒建。"""
        super().__init__(tmp_path, events=events, extra_game=True)
        self.configure_controller(policy, stop)

    def configure_controller(self, policy, stop):
        """由可信测试装配方显式设置供应商工厂和等待依赖。"""
        self.providers = {}
        self.agents = {}
        self.gates = {}
        self.external = set()
        self.factory_calls = []
        self.observations = []
        if policy is None:
            policy = DriverPolicy(RetryPolicy(2, 10, 20), immediate_wait)
        self.controller = RuntimeController(
            self.registry, self.factory, policy, wait_stop=stop
        )

    def factory(self, runtime, seat, boundary):
        """显式构造真实 BaseAgent；工厂不把全知状态放进模型上下文。"""
        key = (runtime.engine.game_id, seat)
        self.factory_calls.append(key)
        self.gates[key] = boundary
        if key in self.external:
            return None
        provider = self.providers.setdefault(key, ScriptProvider())
        identity = AgentIdentity(key[0], seat, f"agent{int(seat)}", "offline-model")
        settings = ModelSettings(
            {}, (), ({"role": "system", "content": "injected synthetic prompt"},)
        )
        audit = AuditConfig(
            runtime.database.connection, identity, PRICE, utc, ("sk-synthetic-secret",)
        )
        agent = BaseAgent(provider, boundary, audit, settings)
        self.agents[key] = agent
        return agent

    def provider(self, seat=Seat.LANDLORD, *, game_id="game", script=()):
        """在驱动开始前显式注入本席假供应商。"""
        key = (game_id, seat)
        provider = ScriptProvider(script)
        self.providers[key] = provider
        return provider

    async def control(self, game_id, action):
        """供真实 RefereeApi._control 使用，非成功桩。"""
        return await self.controller.control(game_id, action)

    def events(self, game_id="game"):
        """直接读真实 SQLite，保留实际审计/事件归属。"""
        return read_events(self.registry.database.connection, game_id)

    async def close(self):
        """可信测试入口已退出后停止受管驱动，再委托 B1 关库。"""
        await self.controller.close()


async def cancelled(task):
    try:
        await task
    except asyncio.CancelledError:
        return
    raise AssertionError("Expected cancelled driver Task")


async def started(instance, provider, game_id="game"):
    task = instance.controller.launch(game_id)
    await asyncio.wait_for(provider.block.entered.wait(), 2)
    return task
