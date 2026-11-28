import csv
import json
from io import StringIO

from stats_fixtures import finish_all, initialize, snapshots

from pkddz.stats.scoreboard import (
    build_scoreboard,
    render_csv,
    render_json,
    render_markdown,
)


def test_all_three_renderers_preserve_every_value(connection):
    initialize(connection)
    finish_all(connection)
    board = build_scoreboard(snapshots(connection), "main")
    data = json.loads(render_json(board))
    csv_rows = list(csv.DictReader(StringIO(render_csv(board))))
    markdown = markdown_rows(render_markdown(board))
    assert len(data["rows"]) == len(csv_rows) == len(markdown) == 3
    for index, row in enumerate(data["rows"]):
        assert_values(row, csv_rows[index], markdown[index])
    assert data["bootstrap"] == {"resamples": 5000, "seed": 0}
    assert data["diagnostics"][0]["code"] == "ACCOUNTING_UNVERIFIED"
    assert render_json(board) == render_json(
        build_scoreboard(snapshots(connection)[::-1], "main")
    )


def markdown_rows(markdown):
    lines = markdown.splitlines()
    fields = lines[2].removeprefix("| ").removesuffix(" |").split(" | ")
    return [dict(zip(fields, table_values(line), strict=True)) for line in lines[4:]]


def table_values(line):
    return line.removeprefix("| ").removesuffix(" |").split(" | ")


def assert_values(expected, csv_row, markdown_row):
    for key, value in expected.items():
        assert_cell(value, csv_row[key])
        assert_cell(value, markdown_row[key])


def assert_cell(value, rendered):
    if isinstance(value, str):
        assert value == rendered
    else:
        assert value == json.loads(rendered)


def test_unknown_values_remain_null_in_all_outputs(connection):
    initialize(connection, count=1)
    board = build_scoreboard(snapshots(connection), "main")
    parsed = json.loads(render_json(board))["rows"][0]
    assert (
        parsed["recorded_cost_usd"]
        is parsed["mean_score"]
        is parsed["confidence"]
        is None
    )
    assert parsed["accounting_complete"] is False
    assert "null" in render_csv(board)
    assert "null" in render_markdown(board)


def test_markdown_escapes_untrusted_track_text(connection):
    initialize(connection, track="line|break\nnext", count=1)
    board = build_scoreboard(snapshots(connection), "line|break\nnext")
    rendered = render_markdown(board)
    assert "line\\|break\\nnext" in rendered
    assert len(rendered.splitlines()) == 7
