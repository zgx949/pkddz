"""DeepSeek 实盘 safety_tokens=0 扩展；所有未知/非零明细仍 fail-closed。"""

from copy import deepcopy

import pytest
from sdk_fixtures import invocation
from test_deepseek_agent import DeepSeekAdapter, document

from pkddz.agents import Usage
from pkddz.agents.deepseek_agent import _usage
from pkddz.agents.sdk_json import SDKError

REAL_USAGE = {
    "prompt_tokens": 6693,
    "completion_tokens": 71,
    "total_tokens": 6764,
    "prompt_cache_hit_tokens": 6016,
    "prompt_cache_miss_tokens": 677,
    "prompt_tokens_details": {"cached_tokens": 6016},
    "completion_tokens_details": {"reasoning_tokens": 0, "safety_tokens": 0},
}


@pytest.fixture
async def adapter(monkeypatch):
    instance = DeepSeekAdapter(monkeypatch)
    yield instance
    await instance.close()


async def test_real_zero_safety_usage_survives_sdk_and_raw_http(adapter):
    reply = document([invocation()])
    reply["usage"] = deepcopy(REAL_USAGE)
    assert _usage(reply) == Usage(6693, 71, 6016)
    adapter.script.append((200, reply))
    response = await adapter.provider.complete(adapter.request())
    assert response.usage == Usage(6693, 71, 6016)
    assert response.raw["_http_response"]["usage"] == REAL_USAGE
    assert response.raw["usage"] == REAL_USAGE
    assert len(response.calls) == 1 and response.calls[0].name == "get_rules"
    assert len(adapter.requests) == 1
    assert not adapter.provider.session.is_incomplete


@pytest.mark.parametrize("value", [1, 71, False, True, -1, 0.0, 1.0, "0", None])
async def test_safety_tokens_only_accepts_exact_integer_zero(adapter, value):
    reply = document([invocation()])
    reply["usage"] = deepcopy(REAL_USAGE)
    reply["usage"]["completion_tokens_details"]["safety_tokens"] = value
    with pytest.raises(ValueError):
        _usage(reply)
    adapter.script.append((200, reply))
    response = await adapter.provider.complete(adapter.request())
    assert response.usage is None and response.calls == ()
    assert response.raw["invalid_response"] is True
    assert adapter.provider.session.is_incomplete
    with pytest.raises(SDKError):
        await adapter.provider.complete(adapter.request())
    assert len(adapter.requests) == 1


@pytest.mark.parametrize("value", [0, 1, False])
async def test_zero_safety_does_not_allow_other_new_billing_details(adapter, value):
    reply = document([invocation()])
    reply["usage"] = deepcopy(REAL_USAGE)
    reply["usage"]["completion_tokens_details"]["unknown_new_tokens"] = value
    with pytest.raises(ValueError, match="未支持"):
        _usage(reply)
    adapter.script.append((200, reply))
    response = await adapter.provider.complete(adapter.request())
    assert response.usage is None and response.calls == ()
    assert adapter.provider.session.is_incomplete
    assert len(adapter.requests) == 1
