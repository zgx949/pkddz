"""合法持久日志经 HTTP 的深度、节点、凭据与历史 usage 回归。"""

import json
from contextlib import closing

import pytest
from starlette.testclient import TestClient
from tests.server.audit.test_agent_logs import URL, log_call
from tests.server.director.referee_support import AUTH, harness

from pkddz.server.app import create_app
from pkddz.store import append_llm_call, open_database

MARKER = "syntheticopaque123"


def http_entry(tmp_path, *, raw_error=None, **updates):
    setup = harness(tmp_path)
    with closing(open_database(setup.config.referee.database)) as connection:
        identifier = append_llm_call(connection, log_call().model_copy(update=updates))
        if raw_error is not None:
            # 历史原文错误链：避免写入时的 Bearer 脱敏提前消除本次读取探针。
            connection.execute(
                "UPDATE llm_calls SET error=? WHERE id=?", (raw_error, identifier)
            )
            connection.commit()
    before = setup.config.referee.database.read_bytes()
    with TestClient(create_app(setup.config), raise_server_exceptions=False) as client:
        response = client.get(URL + "?limit=1", headers=AUTH)
    assert response.status_code == 200
    assert len(response.content) < 262144
    assert setup.config.referee.database.read_bytes() == before
    return response, response.json()["items"][0]


@pytest.mark.parametrize(
    "updates",
    [
        {"request": {"headers": [["x-api-key", MARKER]]}},
        {"error": r"HTTP error: \"token\": \"syntheticopaque123\""},
        {"error": r'HTTP error: \\"api_key\\": \\"syntheticopaque123\\"'},
        {"error": "Authorization: Bearer " + MARKER},
    ],
)
def test_credentials_never_reach_summary_normalized_or_raw_json(tmp_path, updates):
    response, _entry = http_entry(
        tmp_path, raw_error=updates.get("error"), response={"text": MARKER}, **updates
    )
    assert MARKER not in response.text


def wrapped(value, levels):
    for _index in range(levels):
        value = {"layer": value}
    return value


def test_composed_180_180_190_depth_is_http_200_and_valid_truncated_entry(tmp_path):
    inner = '{"token":"' + MARKER + '"}'
    for _index in range(190):
        inner = '{"x":' + inner + "}"
    middle = wrapped({"text": inner}, 180)
    value = wrapped({"text": json.dumps(middle)}, 180)
    response, entry = http_entry(tmp_path, response=value, error=MARKER)
    assert MARKER not in response.text
    assert entry["id"] > 0 and entry["phase"] == "play"
    assert entry["request"]["messages"] == []
    assert "已隐藏" in entry["error"]["summary"]


def test_100000_empty_lists_have_a_strict_final_http_body_bound(tmp_path):
    response, entry = http_entry(
        tmp_path, response={"content": [[] for _ in range(100000)]}
    )
    assert len(response.content) < 4096
    assert "已隐藏" in entry["response"]["raw"]


def test_embedded_json_adds_to_outer_depth_instead_of_resetting_it(tmp_path):
    inner = json.dumps(wrapped({"token": MARKER}, 20))
    value = wrapped({"text": inner}, 20)
    response, entry = http_entry(tmp_path, response=value, error=MARKER)
    assert MARKER not in response.text
    assert "已隐藏" in entry["error"]["summary"]


@pytest.mark.parametrize(
    "response,unknown",
    [
        (None, True),
        ({"usage": {"input_tokens": 10}}, True),
        ({"usage": {"input_tokens": True, "output_tokens": 0}}, True),
        ({"usage": {"input_tokens": 10, "output_tokens": 3}}, False),
        ({"accounting": {"complete": True}}, False),
    ],
)
def test_legacy_unaccounted_usage_does_not_claim_zero_cost(tmp_path, response, unknown):
    _result, entry = http_entry(
        tmp_path,
        response=response,
        cost_usd=0,
        input_tokens=0,
        output_tokens=0,
        error="UNACCOUNTED_USAGE; upstream unavailable",
    )
    if unknown:
        assert entry["cost_usd"] is None and entry["input_tokens"] is None
    else:
        assert entry["cost_usd"] == 0
