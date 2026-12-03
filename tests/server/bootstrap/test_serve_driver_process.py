"""真实信号驱动公开可信工厂；失败存活门区分应用归属与 OS 自动释放。"""

import asyncio
import json

import httpx2
import pytest
from tests.server.bootstrap.serve_process_support import CliProcess
from tests.server.bootstrap.serve_support import REFEREE
from tests.server.bootstrap.test_serve_process import held_body


@pytest.mark.parametrize("mode", ["cooperative", "uncooperative"])
async def test_sigterm_drains_external_request_before_managed_driver(tmp_path, mode):
    service = CliProcess(tmp_path)
    await service.start(driver_mode=mode)
    body = json.dumps({"base_rev": 1, "edits": []}).encode()
    reader, writer = await held_body(
        service,
        "/referee/games/game/overrides",
        body,
        method="PUT",
        credential=REFEREE,
    )
    try:
        await service.wait_event("request_wait", count=1)
        service.terminate()
        await service.wait_event("gate_closed", count=1)
        async with httpx2.AsyncClient(base_url=service.url, trust_env=False) as client:
            assert (await client.get("/director")).status_code == 503
        writer.write(body[1:])
        await writer.drain()
        assert b"200 OK" in await asyncio.wait_for(reader.read(), 5)
        stopped = await service.wait_event("driver_stopped")
        assert stopped["gate_drained"]
        if mode == "uncooperative":
            failure = await service.wait_event("driver_failed_closed")
            assert failure["sql_open"] == 1 and failure["lease"] == "blocked"
            assert not stopped["done"] and service.process.returncode is None
    finally:
        writer.close()
        if mode == "uncooperative":
            service.process.stdin.write(b"release\n")
            await service.process.stdin.drain()
        code = await service.finish()
    assert code == int(mode == "uncooperative")
    await service.wait_event("registry_closed_alive", lease="acquired")
