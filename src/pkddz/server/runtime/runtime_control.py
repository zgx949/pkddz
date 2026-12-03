"""server 在途驱动控制与可取消停机；外部入口须由可信装配方先停止并排干。"""

import asyncio
import math
from collections.abc import Awaitable, Callable
from typing import Literal, cast

from pkddz.agents import DriverPolicy, PricingError, RetryPolicy
from pkddz.engine import GameBoundaryError, GameState, GameStatus
from pkddz.server.director.referee_models import RefereeError
from pkddz.server.runtime.runtime_driver import AgentFactory, GameDriver
from pkddz.server.runtime.runtime_registry import RuntimeRegistry

type StopWait = Callable[[asyncio.Task[object]], Awaitable[bool]]


def _validate_dependencies(
    registry: RuntimeRegistry, factory: AgentFactory, policy: DriverPolicy
) -> None:
    if not isinstance(registry, RuntimeRegistry) or not callable(factory):
        raise TypeError("需要 RuntimeRegistry 与显式 agent 工厂")
    if (
        not isinstance(policy, DriverPolicy)
        or not isinstance(policy.retry, RetryPolicy)
        or not callable(policy.wait)
    ):
        raise TypeError("需要显式 DriverPolicy")


class RuntimeController:
    """拥有受管 Task 与 registry 收尾权；不拥有注入的 Provider/SDKHTTP。

    全部接口限同一 asyncio loop。外部 HTTP/MCP 写者与已交出的 sessions，
    必须由可信装配方先停止准入并排干，再调用 close；本类不撤销这些引用。
    """

    def __init__(
        self,
        registry: RuntimeRegistry,
        agent_factory: AgentFactory,
        policy: DriverPolicy,
        *,
        stop_timeout_s: float = 5.0,
        wait_stop: StopWait | None = None,
    ) -> None:
        """显式依赖注入；timeout 必须有限且为正，非法类型立即拒绝。"""
        _validate_dependencies(registry, agent_factory, policy)
        if type(stop_timeout_s) not in (int, float):
            raise TypeError("停止时限必须为有限正数")
        if not math.isfinite(stop_timeout_s) or stop_timeout_s <= 0:
            raise ValueError("停止时限必须为有限正数")
        if wait_stop is not None and not callable(wait_stop):
            raise TypeError("停止等待必须可调用")
        self._registry = registry
        self._factory = agent_factory
        self._policy = policy
        self._timeout = stop_timeout_s
        self._wait_stop = wait_stop
        self._drivers: dict[str, GameDriver] = {}
        self._closing = False
        self._closed = False
        self._close_lock = asyncio.Lock()

    def _can_run(self) -> bool:
        return not self._closing and not self._closed

    def _require_open(self) -> None:
        if not self._can_run():
            raise GameBoundaryError("运行时控制器正在关闭或已关闭")

    def _driver(self, game_id: str) -> GameDriver:
        self._require_open()
        if not isinstance(game_id, str) or not game_id:
            raise GameBoundaryError("需要非空局标识")
        runtime = self._registry.game(game_id)
        if game_id not in self._drivers:
            self._drivers[game_id] = GameDriver(
                runtime, self._factory, self._policy, self._can_run
            )
        driver = self._drivers[game_id]
        self._require_available(driver)
        return driver

    def _require_available(self, driver: GameDriver) -> None:
        if driver.is_active() and driver.isolated:
            raise RefereeError(503, "Game control unavailable")

    def launch(self, game_id: str) -> asyncio.Task[GameState]:
        """同步校验准入并返回唯一 Task；活跃、hold、隔离或关闭均拒绝。"""
        driver = self._driver(game_id)
        if driver.runtime.control_lock.locked():
            raise GameBoundaryError("该局控制尚在进行")
        return driver.launch()

    def driver_task(self, game_id: str) -> asyncio.Task[GameState] | None:
        """只读查询已登记驱动的当前 Task；不惰性附着、不修改状态或绕过关闭准入。"""
        if not isinstance(game_id, str) or not game_id:
            raise GameBoundaryError("需要非空局标识")
        driver = self._drivers.get(game_id)
        if driver is None:
            return None
        return driver.task

    def provider_exhausted(self, game_id: str) -> bool:
        """只读已完成代理的平台重试终态，区别显式暂停和账本故障。"""
        driver = self._drivers.get(game_id)
        if driver is None or driver.is_active():
            return False
        if driver.task is None or driver.task.cancelled():
            return False
        if driver.task.exception() is not None:
            return False
        agent = driver.suspension_owner()
        return agent is not None and agent.suspension_error is not None

    async def _stop(self, driver: GameDriver) -> None:
        if not driver.is_active():
            return
        task = driver.task
        if task is None:
            raise GameBoundaryError("活跃驱动缺少任务")
        task.cancel()
        try:
            await self._wait(task)
        finally:
            # 注入等待的布尔值不能替代真实 Task.done；取消等待者同样保留活引用。
            driver.isolated = not task.done()
        if driver.isolated:
            raise RefereeError(503, "Game control unavailable")

    async def _wait(self, task: asyncio.Task[GameState]) -> None:
        if self._wait_stop is None:
            await asyncio.wait({task}, timeout=self._timeout)
            return
        result = await self._wait_stop(cast("asyncio.Task[object]", task))
        if type(result) is not bool:
            raise TypeError("停止等待必须返回布尔值")

    async def suspend(self, game_id: str) -> GameState:
        """先 hold、取消并有界等 Task，再短持工具锁核实真实目标。"""
        driver = self._driver(game_id)
        try:
            await self._suspend(driver)
        except GameBoundaryError:
            await driver.runtime.engine.drain_notifications()
            raise
        await driver.runtime.engine.drain_notifications()
        return self._confirmed_suspension(driver)

    def _confirmed_suspension(self, driver: GameDriver) -> GameState:
        # drain 已退出全部锁且可能让另一次显式控制完成；返回前同步复核真实事实。
        runtime = driver.runtime
        runtime.tools.validate()
        state = runtime.engine.state
        if state.status != GameStatus.SUSPENDED:
            raise GameBoundaryError("等待通知期间暂停事实已变化")
        if (
            driver.suspension_owner() is None
            and runtime.manual_suspension_seq != state.events[-1].seq
        ):
            raise GameBoundaryError("等待通知期间暂停归属已变化")
        return state

    async def _suspend(self, driver: GameDriver) -> None:
        runtime = driver.runtime
        async with runtime.control_lock:
            self._require_open()
            self._require_available(driver)
            initial_turn_id = None
            if driver.is_active():
                initial_turn_id = driver.target_turn_id
            driver.manual_hold = True
            await self._stop(driver)
            async with runtime.tools.acquire_lock():
                await self._suspend_locked(driver, initial_turn_id)

    async def _suspend_locked(
        self, driver: GameDriver, initial_turn_id: int | None
    ) -> None:
        runtime = driver.runtime
        runtime.tools.validate()
        state = runtime.engine.state
        if state.status == GameStatus.SUSPENDED:
            if driver.suspension_owner() is None:
                await runtime.suspend_manual_locked()
            return
        if state.status != GameStatus.PLAYING:
            raise GameBoundaryError("当前状态不能暂停")
        turn = runtime.turn_runtime()
        if initial_turn_id is not None and turn.turn_id != initial_turn_id:
            raise GameBoundaryError("原目标回合已推进，保持驱动等待显式控制")
        await runtime.suspend_manual_locked()

    async def resume(self, game_id: str) -> GameState:
        """按 gate 或 B1 manual seq 归属恢复；未解输入/费用错误保持 hold。"""
        driver = self._driver(game_id)
        try:
            await self._resume(driver)
        except GameBoundaryError:
            await driver.runtime.engine.drain_notifications()
            raise
        await driver.runtime.engine.drain_notifications()
        return driver.runtime.engine.state

    async def _resume(self, driver: GameDriver) -> None:
        runtime = driver.runtime
        async with runtime.control_lock:
            self._require_open()
            self._require_available(driver)
            if driver.is_active():
                raise GameBoundaryError("活跃驱动不能恢复")
            async with runtime.tools.acquire_lock():
                runtime.tools.validate()
                status = runtime.engine.state.status
            if status == GameStatus.PLAYING:
                if driver.manual_hold:
                    self._restart(driver)
                return
            if status != GameStatus.SUSPENDED:
                raise GameBoundaryError("当前状态不能恢复")
            driver.manual_hold = True
            await self._resume_owned(driver)
            self._restart(driver)

    async def _resume_owned(self, driver: GameDriver) -> None:
        agent = driver.suspension_owner()
        if agent is None:
            async with driver.runtime.tools.acquire_lock():
                await driver.runtime.resume_manual_locked()
            return
        # 此窄调用外不得扩大 ValueError 捕获，避免误认其它业务失败为输入错误。
        try:
            await agent.resume()
        except (PricingError, ValueError) as error:
            if isinstance(error, GameBoundaryError):
                raise
            raise GameBoundaryError("驱动暂停原因尚未解除") from error

    def _restart(self, driver: GameDriver) -> None:
        driver.manual_hold = False
        driver.launch()

    async def control(
        self, game_id: str, action: Literal["suspend", "resume"]
    ) -> GameState:
        """直接满足现有 RefereeResources.control；不新增 HTTP 状态契约。"""
        self._require_open()
        if action == "suspend":
            return await self.suspend(game_id)
        if action == "resume":
            return await self.resume(game_id)
        raise GameBoundaryError("未知运行时控制动作")

    async def close(self) -> None:
        """首 await 前封准入；取消可重试，活隔离任务不关闭库或提前释放租约。"""
        self._closing = True
        async with self._close_lock:
            if self._closed:
                return
            for driver in self._drivers.values():
                await self._close_driver(driver)
            await self._registry.close()
            self._closed = True

    async def _close_driver(self, driver: GameDriver) -> None:
        async with driver.runtime.control_lock:
            driver.manual_hold = True
            self._require_available(driver)
            await self._stop(driver)
