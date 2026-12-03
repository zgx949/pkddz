"""只在真实窄门委托前后注入测试门；不实现工具、预算或生命周期成功桩。"""

import asyncio

from tests.server.runtime.control_support import ControlHarness

from pkddz.agents import BaseAgent, ModelSettings


class ToolBarrier:
    """可信工厂包裹公开 PlayerBoundary；门内仍完整执行实际 B1 桥。"""

    def __init__(self, gate, call_id, *, before=False):
        """选择一个工具时点；其它方法全部直接委托同一稳定 gate。"""
        self.gate = gate
        self.call_id = call_id
        self.before = before
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.dispatched = []
        self.prepared = []

    def execution_scope(self):
        """保留真实同 Task 工具执行锁。"""
        return self.gate.execution_scope()

    async def prepare(self, call):
        """原预检/缓存优先于任何预算预留。"""
        self.prepared.append(call)
        return await self.gate.prepare(call)

    async def dispatch(self, call):
        """已完成的真实 dispatch 只执行一次；事件门不修改返回结果。"""
        if self.before:
            await self._barrier(call)
        result = await self.gate.dispatch(call)
        self.dispatched.append(call)
        if not self.before:
            await self._barrier(call)
        return result

    async def _barrier(self, call):
        if call.call_id == self.call_id:
            self.entered.set()
            await self.release.wait()

    async def fault(self, fault):
        """保留原判罚边界。"""
        await self.gate.fault(fault)

    async def suspend(self, detail, *, cause):
        """保留 gate 所有权见证与原桥持久化。"""
        await self.gate.suspend(detail, cause=cause)

    async def resume(self):
        """保留 gate 与原桥恢复的双重核验。"""
        await self.gate.resume()


class ToolHarness(ControlHarness):
    """工厂显式注入公开窄门包装，真实 BaseAgent 继续拥有 pending。"""

    def __init__(self, tmp_path, call_id, *, before=False):
        """记录门的配置，不修改任何 agents 实例方法。"""
        self.call_id = call_id
        self.before = before
        self.barriers = {}
        super().__init__(tmp_path)

    def factory(self, runtime, seat, boundary):
        """使用原测试装配产生的审计参数，直接构造真实 BaseAgent。"""
        original = super().factory(runtime, seat, boundary)
        if original is None:
            return None
        key = (runtime.engine.game_id, seat)
        barrier = ToolBarrier(boundary, self.call_id, before=self.before)
        self.barriers[key] = barrier
        settings = ModelSettings({}, (), ({"role": "system", "content": "offline"},))
        agent = BaseAgent(self.providers[key], barrier, original.audit.config, settings)
        self.agents[key] = agent
        return agent
