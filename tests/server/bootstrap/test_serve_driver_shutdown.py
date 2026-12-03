"""外部请求先排干，再停真实受管 Task；取消/不合作时保持数据库所有权。"""

import asyncio

import httpx2
import pytest
from tests.server.bootstrap.serve_driver_support import InjectedAgent
from tests.server.bootstrap.test_serve_lifespan import PendingRequest, pending_endpoint
from tests.server.runtime.control_stop_support import StopBarrier
from tests.tournament.test_existing_database import lease_process

from pkddz.server.director.referee_models import RefereeError


async def assert_leased(bundle, tmp_path):
    assert bundle.database.connection.execute("SELECT 1").fetchone()[0] == 1
    assert (await lease_process(tmp_path / "facts.sqlite")).stdout.strip() == "blocked"


async def test_external_drain_precedes_driver_cancel_and_cancelled_close_retries(
    tmp_path,
):
    injected = InjectedAgent()
    barrier = StopBarrier()
    bundle = await injected.bundle(tmp_path, barrier.wait)
    external = PendingRequest()
    bundle.inner.add_api_route("/pending", pending_endpoint(external))
    async with bundle.inner.router.lifespan_context(bundle.inner):
        task = bundle.controller.launch("game")
        await injected.provider.block.entered.wait()
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(bundle.app), base_url="http://localhost"
        ) as client:
            request = asyncio.create_task(client.get("/pending"))
            await external.entered.wait()
            started = asyncio.Event()
            closing = asyncio.create_task(close_started(bundle, started))
            await started.wait()
            assert (await client.get("/")).status_code == 503
            assert not injected.provider.block.cancelled.is_set()
            await assert_leased(bundle, tmp_path)
            external.release.set()
            assert (await request).status_code == 200
            await barrier.entered.wait()
            assert task.cancelled()
            closing.cancel()
            with pytest.raises(asyncio.CancelledError):
                await closing
            await assert_leased(bundle, tmp_path)
            barrier.release.set()
            await asyncio.gather(bundle.close(), bundle.close())
    assert not injected.provider.closed
    assert injected.runtimes[0].database.connection is bundle.database.connection
    assert (await lease_process(tmp_path / "facts.sqlite")).stdout.strip() == "acquired"


async def close_started(bundle, started):
    started.set()
    await bundle.close()


async def test_uncooperative_driver_keeps_live_connection_and_lease_until_natural_done(
    tmp_path,
):
    injected = InjectedAgent()
    injected.provider.block.swallow = True

    async def timed_out(task):
        await injected.provider.block.cancelled.wait()
        assert not task.done()
        return False

    bundle = await injected.bundle(tmp_path, timed_out)
    context = bundle.inner.router.lifespan_context(bundle.inner)
    await context.__aenter__()
    task = bundle.controller.launch("game")
    await injected.provider.block.entered.wait()
    try:
        with pytest.raises(RefereeError) as error:
            await context.__aexit__(None, None, None)
        assert error.value.status == 503
        assert not task.done()
        await assert_leased(bundle, tmp_path)
        injected.provider.block.release.set()
        await task
        await bundle.close()
    finally:
        injected.provider.block.release.set()
        await task
        await bundle.close()
    assert not injected.provider.closed
    assert (await lease_process(tmp_path / "facts.sqlite")).stdout.strip() == "acquired"
