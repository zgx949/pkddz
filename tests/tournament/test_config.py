from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError
from typer.testing import CliRunner

from pkddz.cli import app
from pkddz.tournament._demo import prepare_demo
from pkddz.tournament.config import ConfigError, TrackConfig, load_track, read_yaml

DEMO_PATH = Path(__file__).resolve().parents[2] / "configs/tracks/bot_demo.yaml"


def demo_track(root):
    prepare_demo(root)
    return load_track(DEMO_PATH, root=root)


def changed_track(track, **changes):
    config = TrackConfig.model_validate({**track.config.model_dump(), **changes})
    return replace(track, config=config)


def test_frozen_schema_references_and_scale(tmp_path):
    track = demo_track(tmp_path)
    assert track.config.id == "bot_demo"
    assert len(track.dealset.deals) == 2
    assert track.config.agents == ("bot_random_a", "bot_greedy", "bot_random_b")
    assert track.config.cost_cap_usd == Decimal(1)
    assert track.config.budget.snapshot().time_left_ms == 120000
    assert track.config.retry.max_attempts == 5
    assert {agent.model_id for agent in track.agents} == {"random", "greedy"}
    assert track.rules.version == "r1"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_parallel_games", 0),
        ("max_parallel_games", True),
        ("max_parallel_games", "3"),
        ("cost_cap_usd", -1),
        ("cost_cap_usd", True),
        ("cost_cap_usd", "NaN"),
        ("agents", ["a", "b"]),
        ("agents", ["a", "a", "b"]),
        ("agents", ["a", "b", "../secret"]),
        ("surprise", "secret"),
        ("budget", {"turn_time_ms": 120, "queries": 1, "submits": 3}),
        ("budget", {"turn_time_ms": False, "queries": 1, "submits": 2}),
        ("retry", {"max_attempts": 0, "backoff_base_ms": 1, "backoff_max_ms": 1}),
    ],
)
def test_track_rejects_invalid_values(tmp_path, field, value):
    track = demo_track(tmp_path)
    with pytest.raises(ValidationError):
        TrackConfig.model_validate({**track.config.model_dump(), field: value})


@pytest.mark.parametrize("content", ["[]", "id: x\nid: y", "!!python/object:x {}"])
def test_yaml_safe_and_unique(tmp_path, content):
    path = tmp_path / "bad.yaml"
    path.write_text(content)
    with pytest.raises(ConfigError):
        read_yaml(path)


def test_missing_references_are_loud(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_track(DEMO_PATH, root=tmp_path)


@pytest.mark.parametrize("field", ["id", "concurrency", "prompt_version"])
def test_agent_constraints_and_single_wire_prompt(tmp_path, field):
    demo_track(tmp_path)
    path = tmp_path / "configs/agents/bot_random_a.yaml"
    payload = yaml.safe_load(path.read_text())
    payload[field] = {"id": "other", "concurrency": 0, "prompt_version": "v2"}[field]
    path.write_text(yaml.safe_dump(payload))
    with pytest.raises(ConfigError):
        load_track(DEMO_PATH, root=tmp_path)


def test_bad_backoff_and_rules(tmp_path):
    track = demo_track(tmp_path)
    payload = track.config.model_dump(mode="json")
    payload["retry"]["backoff_max_ms"] = 1
    path = tmp_path / "track.yaml"
    path.write_text(yaml.safe_dump(payload))
    with pytest.raises(ConfigError, match="退避"):
        load_track(path, root=tmp_path)
    rules = tmp_path / "configs/rules/default.yaml"
    rules.write_text("version: r1\nallow_four_with_two: nope")
    with pytest.raises(ConfigError, match="配置字段"):
        load_track(DEMO_PATH, root=tmp_path)


def test_cli_error_never_echoes_input_secret(tmp_path):
    path = tmp_path / "secret.yaml"
    path.write_text("id: sk-never-log-me\napi_key: sk-never-log-me")
    result = CliRunner().invoke(app, ["run", str(path), "--data-root", str(tmp_path)])
    assert result.exit_code == 1
    assert "启动失败" in result.output
    assert "sk-never-log-me" not in result.output


def test_demo_existing_input_is_validated_not_overwritten(tmp_path):
    track = demo_track(tmp_path)
    path = tmp_path / track.config.dealset
    path.write_text("{}")
    prepare_demo(tmp_path)
    assert path.read_text() == "{}"
    with pytest.raises(ValueError):
        load_track(DEMO_PATH, root=tmp_path)
