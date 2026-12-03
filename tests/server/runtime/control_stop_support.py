"""B2 停机注入门与真实连接/跨进程租约见证。"""

import asyncio
import sqlite3

import pytest
from tests.tournament.test_existing_database import lease_process


class StopBarrier:
    """等到真实 Task 完成后阻塞停止者，确定性覆盖取消与并发 close。"""

    def __init__(self):
        """没有真实 timeout/sleep，也不改变驱动任务的取消状态。"""
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.tasks = []

    async def wait(self, task):
        """布尔返回故意为 False；生命周期必须依据真实 done。"""
        self.tasks.append(task)
        await asyncio.wait({task})
        self.entered.set()
        await self.release.wait()
        return False


async def assert_open_and_leased(instance):
    assert instance.registry.database.connection.execute("SELECT 1").fetchone()[0] == 1
    assert (await lease_process(instance.path)).stdout.strip() == "blocked"


async def assert_closed_and_released(instance):
    with pytest.raises(sqlite3.ProgrammingError):
        instance.registry.database.connection.execute("SELECT 1")
    assert (await lease_process(instance.path)).stdout.strip() == "acquired"


async def attempted(operation):
    entered = asyncio.Event()

    async def call():
        entered.set()
        await operation()

    task = asyncio.create_task(call())
    await entered.wait()
    return task
