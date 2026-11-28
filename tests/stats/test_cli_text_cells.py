import json

import yaml
from stats_cli_fixtures import DEMO_PATH, decode_records, invoke_cli, read_snapshots


def test_real_run_literal_null_track_and_six_stats_commands(tmp_path):
    original = invoke_cli(["run", str(DEMO_PATH), "--data-root", str(tmp_path)])
    assert original.exit_code == 0, original.stderr
    assert "完成 12 局" in original.stdout
    configuration = yaml.safe_load(DEMO_PATH.read_text())
    configuration["id"] = "null"
    path = tmp_path / "literal-null-track.yaml"
    path.write_text(yaml.safe_dump(configuration))
    database = tmp_path / "data/pkddz.sqlite3"
    literal = invoke_cli(
        ["run", str(path), "--database", str(database), "--data-root", str(tmp_path)]
    )
    assert literal.exit_code == 0, literal.stderr
    assert "完成 12 局" in literal.stdout
    inputs = read_snapshots(database)
    assert len(inputs) == 24
    assert len([item for item in inputs if item.game.track_id == "null"]) == 12
    expected_none, expected_literal = output_pair(database, "json")
    none_rows = json.loads(expected_none)["rows"]
    literal_rows = json.loads(expected_literal)["rows"]
    assert_comparison_types(none_rows, literal_rows)
    for output_format in ("csv", "markdown"):
        assert_text_pair(database, output_format, (none_rows, literal_rows))
    assert read_snapshots(database) == inputs


def output_pair(database, output_format):
    args = [
        "stats",
        "bot_demo",
        "--database",
        str(database),
        "--seed",
        "-17",
        "--resamples",
        "8000",
        "--format",
        output_format,
    ]
    absent = invoke_cli(args)
    literal = invoke_cli([*args, "--compare-with", "null"])
    assert absent.exit_code == literal.exit_code == 0
    assert absent.stderr == literal.stderr == ""
    return absent.stdout, literal.stdout


def assert_text_pair(database, output_format, expected):
    absent, literal = output_pair(database, output_format)
    assert absent != literal
    none_rows = decode_records(absent, output_format)
    literal_rows = decode_records(literal, output_format)
    assert none_rows == expected[0]
    assert literal_rows == expected[1]
    assert_comparison_types(none_rows, literal_rows)


def assert_comparison_types(none_rows, literal_rows):
    assert all(row["compare_with"] is None for row in none_rows)
    assert all(row["compare_with"] == "null" for row in literal_rows)
    assert all(type(row["compare_with"]) is str for row in literal_rows)
    assert all(
        row["games"] == 12 and row["completed_deals"] == 2 for row in literal_rows
    )
