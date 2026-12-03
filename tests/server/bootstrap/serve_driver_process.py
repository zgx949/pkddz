"""仅合成测试进程：公开工厂注入真实驱动与 SIGTERM 失败后存活门。"""

import asyncio
import json
import os
import signal
import sys
from pathlib import Path

import uvicorn
from tests.server.bootstrap.serve_driver_support import InjectedAgent
from tests.server.bootstrap.serve_support import REFEREE
from tests.tournament.test_existing_database import lease_process

from pkddz.server.bootstrap.serve_config import load_manifest
from pkddz.server.bootstrap.serve_lifespan import ServeUvicornServer
from pkddz.server.serve import ServeDependencies, create_serve_app


def emit(event, **facts):
    facts.update(event=event, pid=os.getpid(), task=id(asyncio.current_task()))
    sys.stdout.write("C_TRACE " + json.dumps(facts) + "\n")
    sys.stdout.flush()


def replayed_signal(sig, frame):
    """仅测试：框架重放信号后保留存活门，让独立进程验证失败时的归属。"""
    del frame
    emit("signal_replayed", signal=sig)


async def release_from_parent():
    reader = asyncio.StreamReader()
    protocol = asyncio.StreamReaderProtocol(reader)
    transport, _ = await asyncio.get_running_loop().connect_read_pipe(
        lambda: protocol, sys.stdin
    )
    try:
        assert await reader.readline() == b"release\n"
    finally:
        transport.close()


async def main():
    path = Path(sys.argv[1])
    injected = InjectedAgent()
    injected.provider.block.swallow = sys.argv[3] == "uncooperative"

    async def stop_wait(task):
        await injected.provider.block.cancelled.wait()
        if not injected.provider.block.swallow:
            await asyncio.wait({task})
        emit("driver_stopped", done=task.done(), gate_drained=bundle.app.is_drained)
        return task.done()

    bundle = create_serve_app(
        load_manifest(path),
        REFEREE,
        dependencies=ServeDependencies(
            agent_factory=injected.factory, wait_stop=stop_wait
        ),
    )
    await bundle.start()
    driver = bundle.controller.launch("game")
    await injected.provider.block.entered.wait()
    config = uvicorn.Config(
        bundle.app,
        host="127.0.0.1",
        port=int(sys.argv[2]),
        access_log=False,
        proxy_headers=False,
        forwarded_allow_ips="",
        timeout_graceful_shutdown=1,
    )
    signal.signal(signal.SIGTERM, replayed_signal)
    await ServeUvicornServer(config, bundle.app, 1).serve()
    await finish(bundle, injected, driver, path.parent)
    return int(injected.provider.block.swallow)


async def finish(bundle, injected, driver, directory):
    if not driver.done():
        emit(
            "driver_failed_closed",
            sql_open=bundle.database.connection.execute("SELECT 1").fetchone()[0],
            lease=(await lease_process(directory / "facts.sqlite")).stdout.strip(),
        )
        await release_from_parent()
        injected.provider.block.release.set()
        await driver
    await bundle.close()
    assert not injected.provider.closed


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
