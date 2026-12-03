"""server 可信生命周期绑定；仅委托持久引擎，不参与 T20 的预算结算。"""

from typing import Literal

from pkddz.agents import AgentFault, LifecycleBinding
from pkddz.engine import GameBoundaryError


class RuntimeToolLifecycle:
    """一个固定回合的七字段身份见证，由 PlayerToolBoundary 逐次验证。"""

    def __init__(self, binding: LifecycleBinding) -> None:
        """保存真实工具运行时的绑定；拒绝连接身份不一致的组装。"""
        if binding.connection is not binding.engine.connection:
            raise GameBoundaryError("生命周期必须使用引擎的真实连接")
        self._binding = binding

    @property
    def binding(self) -> LifecycleBinding:
        """返回固定只读见证；不重建引擎、锁或预算。"""
        return self._binding

    async def suspend(
        self, detail: str, *, cause: Literal["provider_error", "manual"]
    ) -> None:
        """持久化该目标回合的暂停；预算归 RetryRunner 独占。"""
        await self.binding.engine.suspend(self.binding.turn_id, cause, detail)

    async def resume(self) -> None:
        """持久化目标回合恢复，不操作预算或桥的暂停所有权。"""
        await self.binding.engine.resume(self.binding.turn_id)

    async def fault(self, fault: AgentFault) -> None:
        """将可信玩家归责委托给当前座位的引擎判罚路径。"""
        await self.binding.engine.fault(
            self.binding.turn_id, self.binding.seat, fault.cause
        )
