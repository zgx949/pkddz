"""T21 N3：本地 Request 损坏不可退款，已确认 IO 故障仍由真实 T20 重试。"""

import asyncio
import json
from pathlib import Path

import httpx2
import pytest
from sdk_fixtures import KEY, invocation
from sdk_integration import game_agent
from tool_repair_support import raw_storage
from tool_support import Table

from pkddz.agents import DriverPolicy, RetryPolicy, TurnOutcome
from pkddz.agents.sdk_json import SDKError
from pkddz.store import read_llm_calls


class SyncOnly(httpx2.SyncByteStream):
    """模拟可信 hook 错将同步流赋给异步客户端。"""

    def __iter__(self):
        """该流只实现同步协议，应在任何底层调用前拒绝。"""
        yield b"changed"


def corrupt_hook(kind):
    async def corrupt(request):
        if kind == "dict":
            request.headers = dict(request.headers)
        elif kind == "none":
            request.headers = None
        elif kind == "sync":
            request.stream = SyncOnly()
        elif kind == "runtime":
            raise RuntimeError("synthetic local error")
        else:
            raise httpx2.ConnectTimeout("synthetic hook timeout")

    return corrupt


@pytest.mark.parametrize("kind", ["dict", "none", "sync", "runtime", "hook-timeout"])
@pytest.mark.parametrize("phase", ["before", "after"])
async def check_local_round(adapter, kind, phase, tmp_path):
    table = Table(tmp_path / "local-error.db", secrets=(KEY,))
    try:
        agent, bridge, observation = await game_agent(adapter, table)
        start = len(table.engine.state.events)
        hooks = adapter.http.client.event_hooks["request"]
        if phase == "before":
            hooks.insert(0, corrupt_hook(kind))
        else:
            hooks.append(corrupt_hook(kind))
        with pytest.raises(SDKError) as caught:
            await agent.run_turn(
                bridge.runtime,
                observation,
                DriverPolicy(
                    RetryPolicy(max_attempts=2, backoff_base_ms=0), bridge.wait
                ),
            )
        assert caught.value.__cause__ is None and caught.value.__context__ is None
        assert KEY not in repr(caught.value) and not getattr(
            caught.value, "__notes__", ()
        )
        rows = read_llm_calls(table.connection, "game")
        assert len(rows) == 1 and not adapter.requests
        _assert_local(rows[0], agent, bridge, table, start)
        preserve(table, rows, adapter, tmp_path)
    finally:
        table.close()


def _assert_local(row, agent, bridge, table, start):
    assert row.response["accounting"]["exact_cost_usd"] is None
    assert not row.response["accounting"]["complete"] and not agent.audit.cost_complete
    assert "platform_failure" not in row.response["error"]
    assert row.response["error"]["type"] == "SDKError"
    assert bridge.runtime.budget is table.tools.turn_budget()
    assert bridge.runtime.budget.snapshot().submits_left == 2
    assert not any(
        event.type in ("ToolCalled", "ActionPlayed", "GameForfeited", "TurnResumed")
        for event in table.engine.state.events[start:]
    )
    assert not agent.audit.cost_complete and KEY.encode() not in raw_storage(table)


def preserve(table, rows, adapter, output):
    """关闭前保全实际SQL/DB/WAL/SHM与HTTP；全部认证均为专用合成值。"""
    (output / "sql-rows.json").write_text(
        json.dumps([row.model_dump(mode="json") for row in rows], ensure_ascii=False)
    )
    (output / "http.json").write_text(
        json.dumps(
            [
                {"url": str(request.url), "body": request.content.decode()}
                for request in adapter.requests
            ]
        )
    )
    database = Path(table.connection.execute("PRAGMA database_list").fetchone()[2])
    for path in database.parent.glob(database.name + "*"):
        (output / (path.name + ".bytes")).write_bytes(path.read_bytes())


class ReadFault(httpx2.AsyncByteStream):
    """在响应体真实读取位置模拟HTTPX网络错误或取消。"""

    def __init__(self, failure):
        """不保存凭据，仅注入测试异常类型。"""
        self.failure = failure

    async def __aiter__(self):
        """在实际响应体读取点抛注入异常；取消保持原类型。"""
        if self.failure is asyncio.CancelledError:
            raise asyncio.CancelledError
        raise self.failure("synthetic response stream fault")
        yield b""


@pytest.mark.parametrize(
    "failure", [httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.ReadTimeout]
)
@pytest.mark.parametrize("phase", ["inner", "read"])
async def check_network_round(adapter, failure, phase, tmp_path):
    table = Table(tmp_path / "network-error.db", secrets=(KEY,))
    try:
        agent, bridge, observation = await game_agent(adapter, table)
        delays = []

        async def wait(delay):
            delays.append(delay)
            await bridge.wait(delay)

        enqueue_network(adapter, failure, phase)
        assert (
            await agent.run_turn(
                bridge.runtime,
                observation,
                DriverPolicy(RetryPolicy(max_attempts=2, backoff_base_ms=17), wait),
            )
            == TurnOutcome.ACCEPTED
        )
        rows = read_llm_calls(table.connection, "game")
        assert len(rows) == len(adapter.requests) == 2 and delays == [17]
        assert rows[0].response["error"]["platform_failure"] == "network"
        assert rows[0].response["accounting"]["exact_cost_usd"] is None
        assert not agent.audit.cost_complete and not adapter.http.guard.pending
        assert not adapter.http.guard.has_network_failure
        assert (
            sum(event.type == "TurnResumed" for event in table.engine.state.events) == 1
        )
        assert (
            sum(event.type == "ActionPlayed" for event in table.engine.state.events)
            == 1
        )
        preserve(table, rows, adapter, tmp_path)
    finally:
        table.close()


def enqueue_network(adapter, failure, phase):
    if phase == "inner":
        adapter.script.append(failure("synthetic transport fault"))
    else:

        async def read_fault(request):
            return httpx2.Response(200, stream=ReadFault(failure), request=request)

        adapter.script.append(read_fault)
    adapter.enqueue(
        [
            invocation(
                "submit", "submit_action", {"cards": "3", "request_id": "recovered"}
            )
        ]
    )


@pytest.mark.parametrize(
    "failure",
    [
        RuntimeError,
        httpx2.LocalProtocolError,
        httpx2.UnsupportedProtocol,
        httpx2.TransportError,
        httpx2.ProtocolError,
    ],
)
async def check_inner_local_error(adapter, failure, tmp_path):
    table = Table(tmp_path / "inner-local.db", secrets=(KEY,))
    try:
        agent, bridge, observation = await game_agent(adapter, table)
        start = len(table.engine.state.events)
        adapter.script.append(failure("synthetic trusted transport local error"))
        with pytest.raises(SDKError):
            await agent.run_turn(
                bridge.runtime,
                observation,
                DriverPolicy(
                    RetryPolicy(max_attempts=2, backoff_base_ms=0), bridge.wait
                ),
            )
        rows = read_llm_calls(table.connection, "game")
        assert len(rows) == len(adapter.requests) == 1
        _assert_local(rows[0], agent, bridge, table, start)
        assert not adapter.http.guard.pending
    finally:
        table.close()


async def check_read_cancel(adapter):
    async def read_cancel(request):
        return httpx2.Response(
            200, stream=ReadFault(asyncio.CancelledError), request=request
        )

    adapter.script.append(read_cancel)
    with pytest.raises(asyncio.CancelledError):
        await adapter.provider.complete(adapter.request())
    assert len(adapter.requests) == 1 and not adapter.http.guard.pending
    assert not adapter.http.guard.has_network_failure
    adapter.enqueue(text="cancel recovered")
    assert (await adapter.provider.complete(adapter.request())).usage is not None


async def check_response_hook_error(adapter, tmp_path):
    table = Table(tmp_path / "response-hook-local.db", secrets=(KEY,))

    async def fail(response):
        assert response.status_code == 200
        raise httpx2.ConnectTimeout("synthetic response hook timeout")

    try:
        agent, bridge, observation = await game_agent(adapter, table)
        start = len(table.engine.state.events)
        adapter.http.client.event_hooks["response"].append(fail)
        adapter.enqueue(text="response hook will reject")
        with pytest.raises(SDKError):
            await agent.run_turn(
                bridge.runtime,
                observation,
                DriverPolicy(
                    RetryPolicy(max_attempts=2, backoff_base_ms=0), bridge.wait
                ),
            )
        rows = read_llm_calls(table.connection, "game")
        assert len(rows) == len(adapter.requests) == 1
        _assert_local(rows[0], agent, bridge, table, start)
    finally:
        table.close()
