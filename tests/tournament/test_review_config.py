"""T15 独立预审 F2/F3：冻结预算上界与公开异常脱敏。"""

import traceback
from contextlib import closing
from dataclasses import replace

import pytest
import yaml
from pydantic import ValidationError
from test_config import DEMO_PATH, demo_track
from typer.testing import CliRunner

from pkddz.cli import app
from pkddz.engine import BudgetExhaustedError, CallKind, CallOutcome
from pkddz.store import open_database, read_events
from pkddz.tournament._bot import ConfiguredBot
from pkddz.tournament._lifecycle import create_scheduled, schedule
from pkddz.tournament.config import BudgetConfig, ConfigError, TrackConfig, load_track

MARKER = "sk-synthetic-review-never-print"


def test_original_seventeen_query_input_rejected():
    with pytest.raises(ValidationError):
        BudgetConfig(turn_time_ms=120000, queries=17, submits=2)


@pytest.mark.parametrize("queries", [0, 3, 16])
async def test_query_budget_reaches_real_turn_and_account(tmp_path, queries):
    track = demo_track(tmp_path)
    budget = BudgetConfig(turn_time_ms=120000, queries=queries, submits=2)
    track = replace(track, config=track.config.model_copy(update={"budget": budget}))
    with closing(open_database(tmp_path / "budget.db")) as connection:
        plan = schedule(track)[0]
        create_scheduled(connection, plan, track)
        driver = ConfiguredBot(connection, plan.record.id, budget, 0)
        await driver.engine.start()
        turn = read_events(connection, plan.record.id)[-1]
        assert turn["payload"]["budget"]["queries_left"] == queries
        for index in range(queries):
            _query(driver, index)
        assert driver.budget.snapshot().queries_left == 0
        with pytest.raises(BudgetExhaustedError):
            driver.budget.reserve("excess", CallKind.QUERY)


def _query(driver, index):
    call_id = f"query-{index}"
    driver.budget.reserve(call_id, CallKind.QUERY)
    driver.budget.commit(call_id, CallOutcome.SUCCESS, reason="review query boundary")


def test_track_yaml_query_limit_and_lower_values(tmp_path):
    track = demo_track(tmp_path)
    payload = track.config.model_dump(mode="json")
    payload["budget"]["queries"] = 17
    path = tmp_path / "track.yaml"
    path.write_text(yaml.safe_dump(payload))
    with pytest.raises(ConfigError, match=r"budget\.queries"):
        load_track(path, root=tmp_path)
    assert TrackConfig.model_validate(track.config.model_dump()).budget.queries == 16


@pytest.mark.parametrize(
    "target", ["track", "budget", "retry", "agent", "params", "voice", "rules"]
)
def test_unknown_keys_and_dictionary_locations_are_redacted(tmp_path, target):
    track = demo_track(tmp_path)
    path = tmp_path / "track.yaml"
    payload = track.config.model_dump(mode="json")
    if target in ("agent", "params", "voice"):
        path = tmp_path / "configs/agents/bot_random_a.yaml"
        payload = yaml.safe_load(path.read_text())
    if target == "rules":
        path = tmp_path / track.config.rules
        payload = yaml.safe_load(path.read_text())
    _insert_marker(payload, target)
    path.write_text(yaml.safe_dump(payload))
    if target in ("agent", "params", "voice", "rules"):
        path = DEMO_PATH
    with pytest.raises(ConfigError) as caught:
        load_track(path, root=tmp_path)
    _check_safe_exception(caught.value)
    assert "<unknown>" in str(caught.value)


def _insert_marker(payload, target):
    if target in ("budget", "retry"):
        payload[target][MARKER] = MARKER
    elif target in ("params", "voice"):
        payload[target] = {MARKER: {"invalid-json-set"}}
    else:
        payload[MARKER] = "extra"


def _check_safe_exception(error):
    assert MARKER not in str(error)
    assert MARKER not in repr(error)
    assert error.__cause__ is None
    assert error.__context__ is None
    assert MARKER not in "".join(traceback.format_exception(error))


@pytest.mark.parametrize("kind", ["value", "yaml", "rules"])
def test_public_error_chain_contains_no_validation_or_yaml_input(tmp_path, kind):
    track = demo_track(tmp_path)
    path = tmp_path / "track.yaml"
    payload = track.config.model_dump(mode="json")
    payload["budget"]["queries"] = MARKER
    content = yaml.safe_dump(payload)
    if kind == "yaml":
        content = f"id: [{MARKER}\n"
    if kind == "rules":
        path = tmp_path / track.config.rules
        content = f"version: r1\nallow_four_with_two: {MARKER}\n"
    path.write_text(content)
    source = path
    if kind == "rules":
        source = DEMO_PATH
    with pytest.raises(ConfigError) as caught:
        load_track(source, root=tmp_path)
    _check_safe_exception(caught.value)
    if kind == "value":
        assert "budget.queries" in str(caught.value)
    response = CliRunner().invoke(
        app, ["run", str(source), "--data-root", str(tmp_path)]
    )
    assert response.exit_code == 1
    assert MARKER not in response.output
