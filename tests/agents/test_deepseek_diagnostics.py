"""Item103 安全状态分类、审核拒答、推理保留及自定义目标计费语义。"""

import json
from dataclasses import replace

import httpx2
import pytest
from pydantic import SecretStr
from tests.agents.test_deepseek_agent import DeepSeekAdapter, document

from pkddz.agents import Unpriced, Usage
from pkddz.agents.deepseek_agent import DeepSeekProvider
from pkddz.agents.sdk_http import SDKHTTP
from pkddz.agents.sdk_json import SDKError

MARKER = "synthetic-item103-upstream-error-credential"


@pytest.mark.parametrize("status", [400, 401, 403, 422])
@pytest.mark.parametrize("body", ["json", "html"])
async def test_status_errors_have_diagnostic_code_and_no_secret_chain(
    monkeypatch, status, body
):
    adapter = DeepSeekAdapter(monkeypatch)

    async def refuse(request):
        if body == "json":
            return httpx2.Response(
                status, json={"error": {"message": MARKER}}, request=request
            )
        return httpx2.Response(
            status, text="<html>" + MARKER + "</html>", request=request
        )

    adapter.script.append(refuse)
    try:
        with pytest.raises(SDKError) as caught:
            await adapter.provider.complete(adapter.request())
        assert f"HTTP {status}" in str(caught.value)
        assert "内容审核" in str(caught.value)
        assert MARKER not in str(caught.value)
        assert caught.value.__cause__ is None and caught.value.__context__ is None
        assert len(adapter.requests) == 1
    finally:
        await adapter.close()


async def test_successful_reasoning_content_is_preserved_in_audit_raw(monkeypatch):
    adapter = DeepSeekAdapter(monkeypatch)
    raw = document(text="final answer")
    raw["choices"][0]["message"]["reasoning_content"] = "原生思考过程"
    adapter.script.append((200, raw))
    try:
        response = await adapter.provider.complete(adapter.request())
        assert response.usage is not None
        assert "原生思考过程" in json.dumps(response.raw, ensure_ascii=False)
    finally:
        await adapter.close()


async def test_success_status_refusal_remains_safe_and_identifiable(monkeypatch):
    adapter = DeepSeekAdapter(monkeypatch)
    raw = document()
    raw["choices"][0]["message"]["refusal"] = "content policy refusal"
    adapter.script.append((200, raw))
    try:
        response = await adapter.provider.complete(adapter.request())
        assert response.usage is None and response.calls == ()
        assert response.raw["failure_kind"] == "refusal"
    finally:
        await adapter.close()


async def test_custom_unpriced_chat_accepts_real_counts_without_official_cache_fields(
    monkeypatch,
):
    adapter = DeepSeekAdapter(monkeypatch)
    await adapter.close()
    adapter.config = replace(
        adapter.config,
        price=Unpriced(),
        api_key=SecretStr(MARKER),
        base_url="https://custom.unit.example",
        budget_limit_enabled=lambda: False,
    )
    adapter.http = SDKHTTP.offline(adapter.config, httpx2.MockTransport(adapter.handle))
    adapter.provider = DeepSeekProvider(adapter.config, adapter.http)
    raw = document(text="custom answer")
    raw["usage"].pop("prompt_cache_hit_tokens")
    raw["usage"].pop("prompt_cache_miss_tokens")
    adapter.script.append((200, raw))
    try:
        response = await adapter.provider.complete(adapter.request())
        assert response.usage == Usage(100, 20)
        assert adapter.requests[-1].url.host == "custom.unit.example"
        assert adapter.provider.session.is_incomplete
    finally:
        await adapter.close()
