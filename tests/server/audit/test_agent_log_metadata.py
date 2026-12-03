"""展示边界元数据体积：合法长时间戳与隐藏条目的所有出口。"""

import json
from contextlib import closing

import pytest
from starlette.testclient import TestClient
from tests.server.audit.test_agent_logs import URL, log_call
from tests.server.director.referee_support import AUTH, harness

from pkddz.server.app import create_app
from pkddz.server.audit import agent_log_view
from pkddz.store import LlmCall, append_llm_call, open_database


def read_entry(tmp_path, **updates):
    setup = harness(tmp_path)
    data = log_call().model_dump()
    data.update(updates)
    call = LlmCall.model_validate(data)
    with closing(open_database(setup.config.referee.database)) as connection:
        append_llm_call(connection, call)
    before = setup.config.referee.database.read_bytes()
    with TestClient(create_app(setup.config), raise_server_exceptions=False) as client:
        response = client.get(URL + "?limit=1", headers=AUTH)
    assert response.status_code == 200
    assert len(response.content) < 262144
    assert setup.config.referee.database.read_bytes() == before
    return response, response.json()["items"][0]


@pytest.mark.parametrize("digits", [1000, 300000])
@pytest.mark.parametrize("hidden", [False, True])
def test_accepted_long_timestamp_is_short_utc_in_normal_and_hidden_entries(
    tmp_path, digits, hidden
):
    timestamp = "2026-11-28T00:00:00." + "1" * digits + "Z"
    output = {"text": "readable model output"}
    if hidden:
        output = {"content": [[] for _index in range(100000)]}
    response, entry = read_entry(tmp_path, ts=timestamp, response=output)
    assert entry["ts"] == "2026-11-28T00:00:00.111111+00:00"
    assert len(response.content) < 4096
    if hidden:
        assert entry["error"] is None
        assert "已隐藏" in entry["response"]["raw"]
    else:
        assert entry["response"]["text"] == "readable model output"


@pytest.mark.parametrize("hidden", [False, True])
def test_all_metadata_strings_are_compact_in_both_views(tmp_path, hidden):
    output = {"text": "normal"}
    if hidden:
        output = {"content": [[] for _index in range(100000)]}
    _response, entry = read_entry(
        tmp_path,
        agent_id="a" * 300000,
        request={"model_id": "m" * 300000},
        response=output,
    )
    assert_metadata_strings(entry)


def assert_metadata_strings(entry):
    strings = {key: value for key, value in entry.items() if isinstance(value, str)}
    assert all(len(value) <= 256 for value in strings.values())


def test_projection_limit_fallback_also_has_bounded_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_log_view, "_VIEW_LIMIT", 1200)
    timestamp = "2026-11-28T00:00:00." + "1" * 300000 + "Z"
    response, entry = read_entry(tmp_path, ts=timestamp, response={"text": "x" * 1000})
    assert len(response.content) < 1200
    assert entry["error"] is None
    assert "已隐藏" in entry["response"]["raw"]
    assert entry["ts"] == "2026-11-28T00:00:00.111111+00:00"
    assert_metadata_strings(entry)


@pytest.mark.parametrize("timestamp", ["invalid" * 100000, "2026-11-28T08:00:00+08:00"])
def test_display_timestamp_normalizes_utc_or_safely_bounds_invalid_text(timestamp):
    entry = agent_log_view.call_entry(log_call(), 1, 1, "play")
    entry["ts"] = timestamp
    clean = agent_log_view.present(entry, ())
    assert len(clean["ts"]) <= 256
    assert len(json.dumps(clean)) < 262144
    if timestamp.startswith("2026"):
        assert clean["ts"] == "2026-11-28T00:00:00.000000+00:00"
