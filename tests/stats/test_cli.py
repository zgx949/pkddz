import json
import os

import pytest
import yaml
from stats_cli_fixtures import (
    DEMO_PATH,
    copy_partial,
    decode_records,
    invoke_cli,
    read_snapshots,
)
from typer.testing import CliRunner

from pkddz.cli import app
from pkddz.stats import BootstrapConfig, build_scoreboard, render_json
from pkddz.tournament import canonical_bytes, create_dealset, dealset_id


@pytest.fixture(scope="module")
def real_demo(tmp_path_factory):
    root = tmp_path_factory.mktemp("t16-cli-demo")
    result = invoke_cli(["run", str(DEMO_PATH), "--data-root", str(root)])
    assert result.exit_code == 0, result.stderr
    assert "完成 12 局" in result.stdout
    database = root / "data/pkddz.sqlite3"
    inputs = read_snapshots(database)
    assert len(inputs) == 12
    assert all(item.game.status == "FINISHED" for item in inputs)
    return root, database


def test_real_demo_all_formats_every_metric_and_bootstrap(real_demo):
    root, database = real_demo
    original_bytes = database.read_bytes()
    inputs = read_snapshots(database)
    config = BootstrapConfig(seed=-17, resamples=8000)
    board = build_scoreboard(inputs, "bot_demo", bootstrap=config)
    expected = json.loads(render_json(board))["rows"]
    for output_format in ("markdown", "csv", "json"):
        assert_demo_output(root, output_format, expected)
    assert database.read_bytes() == original_bytes
    assert read_snapshots(database) == inputs


def assert_demo_output(root, output_format, expected):
    result = invoke_cli(
        [
            "stats",
            "bot_demo",
            "--data-root",
            str(root),
            "--format",
            output_format,
            "--seed",
            "-17",
            "--resamples",
            "8000",
        ]
    )
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    records = decode_records(result.stdout, output_format)
    assert records == expected
    assert records[0]["bootstrap"] == {"seed": -17, "resamples": 8000}
    assert all(
        record["games"] == 12 and record["completed_deals"] == 2 for record in records
    )
    assert all(record["recorded_cost_usd"] is None for record in records)
    assert all(record["accounting_complete"] is False for record in records)


def test_default_format_data_root_env_and_database_override(real_demo, tmp_path):
    root, database = real_demo
    expected = CliRunner().invoke(app, ["stats", "bot_demo", "--data-root", str(root)])
    assert expected.exit_code == 0
    assert expected.stdout.startswith("# bot_demo\n")
    assert "T-16" not in expected.stdout
    environment = {**os.environ, "PKDDZ_DATA_ROOT": str(root)}
    by_env = invoke_cli(["stats", "bot_demo"], env=environment)
    assert by_env.exit_code == 0
    assert by_env.stdout == expected.stdout
    by_database = invoke_cli(
        [
            "stats",
            "bot_demo",
            "--database",
            str(database),
            "--data-root",
            str(tmp_path),
        ]
    )
    assert by_database.exit_code == 0
    assert by_database.stdout == expected.stdout


def test_compare_track_and_disjoint_intersection(real_demo):
    root, database = real_demo
    compare_path = root / "compare.yaml"
    configuration = yaml.safe_load(DEMO_PATH.read_text())
    configuration["id"] = "bot_compare"
    compare_path.write_text(yaml.safe_dump(configuration))
    completed = invoke_cli(
        [
            "run",
            str(compare_path),
            "--database",
            str(database),
            "--data-root",
            str(root),
        ]
    )
    assert completed.exit_code == 0, completed.stderr
    assert "完成 12 局" in completed.stdout
    assert_comparison(database, "bot_compare", expected_deals=2)
    disjoint = create_dealset("t16-cli-disjoint", 2)
    relative = f"data/dealsets/{dealset_id(disjoint)}.json"
    (root / relative).write_bytes(canonical_bytes(disjoint))
    configuration.update(id="bot_disjoint", dealset=relative)
    compare_path.write_text(yaml.safe_dump(configuration))
    completed = invoke_cli(
        [
            "run",
            str(compare_path),
            "--database",
            str(database),
            "--data-root",
            str(root),
        ]
    )
    assert completed.exit_code == 0, completed.stderr
    assert_comparison(database, "bot_disjoint", expected_deals=0)


def assert_comparison(database, other, *, expected_deals):
    inputs = read_snapshots(database)
    board = build_scoreboard(inputs, "bot_demo", compare_with=other)
    expected = json.loads(render_json(board))["rows"]
    for output_format in ("markdown", "csv", "json"):
        assert_comparison_format(database, other, output_format, expected)
    assert all(row.completed_deals == expected_deals for row in board.rows)
    if expected_deals == 0:
        assert any(item.code == "NO_COMPLETE_DEALS" for item in board.diagnostics)
        assert all(row.mean_score is row.usage.cost_usd is None for row in board.rows)


def assert_comparison_format(database, other, output_format, expected):
    result = invoke_cli(
        [
            "stats",
            "bot_demo",
            "--database",
            str(database),
            "--compare-with",
            other,
            "--format",
            output_format,
        ]
    )
    assert result.exit_code == 0, result.stderr
    assert decode_records(result.stdout, output_format) == expected


def test_actual_incomplete_rotation_is_diagnosed_and_excluded(real_demo, tmp_path):
    _, original = real_demo
    database = tmp_path / "partial.sqlite"
    copy_partial(original, database)
    board = build_scoreboard(read_snapshots(database), "bot_demo")
    expected = json.loads(render_json(board))["rows"]
    assert len(board.included_deals) == 1
    assert any(item.code == "INCOMPLETE_ROTATION" for item in board.diagnostics)
    for output_format in ("markdown", "csv", "json"):
        result = invoke_cli(
            [
                "stats",
                "bot_demo",
                "--database",
                str(database),
                "--format",
                output_format,
            ]
        )
        assert result.exit_code == 0, result.stderr
        assert decode_records(result.stdout, output_format) == expected


def test_run_restart_and_dealset_cli_regressions(real_demo, tmp_path):
    root, _ = real_demo
    repeated = invoke_cli(["run", str(DEMO_PATH), "--data-root", str(root)])
    assert repeated.exit_code == 0, repeated.stderr
    assert "完成 0 局，跳过 12 局" in repeated.stdout
    generated = invoke_cli(
        [
            "dealset",
            "create",
            "--seed",
            "t16-cli-regression",
            "--count",
            "2",
            "--out-dir",
            str(tmp_path),
        ]
    )
    assert generated.exit_code == 0, generated.stderr
    dealset = create_dealset("t16-cli-regression", 2)
    assert (tmp_path / f"{dealset_id(dealset)}.json").read_bytes() == canonical_bytes(
        dealset
    )
