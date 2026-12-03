"""C 可信工厂注入真实 BaseAgent；假供应商及等待门均由测试拥有。"""

from tests.agents.runtime.base_fixtures import PRICE
from tests.agents.tooling.tool_support import Clock
from tests.server.bootstrap.serve_support import REFEREE, fixture_manifest
from tests.server.runtime.control_support import ScriptProvider, immediate_wait
from tests.server.runtime.runtime_support import utc

from pkddz.agents import (
    AgentIdentity,
    AuditConfig,
    BaseAgent,
    DriverPolicy,
    ModelSettings,
    RetryPolicy,
)
from pkddz.server.bootstrap.serve_config import load_manifest
from pkddz.server.serve import ServeDependencies, create_serve_app


class InjectedAgent:
    """只托管座位0，其余为外部席；从不构造 SDK 或关闭借用 Provider。"""

    def __init__(self):
        """保存测试拥有的供应商、假时钟与身份见证。"""
        self.provider = ScriptProvider()
        self.clock = Clock()
        self.agents = []
        self.runtimes = []

    def factory(self, runtime, seat, boundary):
        """同 connection/game/seat 原样绑定真实 BaseAgent 审计。"""
        if int(seat) != 0:
            return None
        identity = AgentIdentity(runtime.engine.game_id, seat, "agent0", "offline")
        audit = AuditConfig(runtime.database.connection, identity, PRICE, utc)
        agent = BaseAgent(self.provider, boundary, audit, ModelSettings({}, (), ()))
        self.agents.append(agent)
        self.runtimes.append(runtime)
        return agent

    async def bundle(self, tmp_path, wait_stop=None):
        """通过唯一公开依赖 DTO 装配，无第二 registry/hub/引擎/预算。"""
        path, _ = fixture_manifest(tmp_path)
        dependencies = ServeDependencies(
            agent_factory=self.factory,
            policy=DriverPolicy(RetryPolicy(), immediate_wait),
            clock=self.clock,
            wait_stop=wait_stop,
        )
        bundle = create_serve_app(
            load_manifest(path), REFEREE, dependencies=dependencies
        )
        await bundle.start()
        return bundle
