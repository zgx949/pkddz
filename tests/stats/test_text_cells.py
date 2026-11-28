import csv
import json
from dataclasses import replace
from io import StringIO

import pytest
from stats_cli_fixtures import decode_records, table_values
from stats_fixtures import finish_all, initialize, snapshots

from pkddz.stats import build_scoreboard, render_csv, render_json, render_markdown

TEXT_VALUES = (
    None,
    "",
    "null",
    "true",
    "false",
    "0",
    "-1",
    "1.25",
    "1e3",
    "[]",
    "{}",
    "[null]",
    "NaN",
    "Infinity",
    "-Infinity",
    '"null"',
    "ordinary",
    "中文字符串",
    " leading and trailing ",
    'quote"double',
    "back\\slash",
    "left | right",
    "\r",
    "\n",
    "\r\n",
    "\\n",
    "\t",
    "\x00",
    "\u0085",
    "\u2028",
    "\u2029",
    'mix \\" | \\r\nline\rreturn',
)


@pytest.fixture
def text_board(connection):
    initialize(connection, count=1)
    finish_all(connection)
    board = build_scoreboard(snapshots(connection), "main")
    row = replace(board.rows[0], agent_id='"null"')
    return replace(board, track_id="null", rows=(row,))


@pytest.mark.parametrize("value", TEXT_VALUES)
def test_every_cell_round_trips_value_and_type(text_board, value):
    board = replace(text_board, compare_with=value)
    json_rows = json.loads(render_json(board))["rows"]
    assert json_rows[0]["compare_with"] == value
    for output_format, renderer in (("csv", render_csv), ("markdown", render_markdown)):
        decoded = decode_records(renderer(board), output_format)
        assert decoded == json_rows
        assert type(decoded[0]["compare_with"]) is type(value)
    assert json_rows[0]["track_id"] == "null"
    assert json_rows[0]["agent_id"] == '"null"'


@pytest.mark.parametrize(
    ("value", "cell"),
    [
        (None, "null"),
        ("", '""'),
        ("null", '"null"'),
        ("ordinary", '"ordinary"'),
        ("0", '"0"'),
    ],
)
def test_text_grammar_has_explicit_string_delimiters(text_board, value, cell):
    board = replace(text_board, compare_with=value)
    csv_row = next(csv.DictReader(StringIO(render_csv(board))))
    markdown = render_markdown(board).splitlines()
    markdown_row = dict(
        zip(table_values(markdown[2]), table_values(markdown[4]), strict=True)
    )
    assert csv_row["compare_with"] == cell
    assert markdown_row["compare_with"] == cell
    assert json.loads(cell) == value


def test_absence_and_literal_null_generate_different_text(text_board):
    absent = replace(text_board, compare_with=None)
    literal = replace(text_board, compare_with="null")
    assert render_csv(absent) != render_csv(literal)
    assert render_markdown(absent) != render_markdown(literal)


def test_quoted_false_zero_and_null_do_not_change_metric_types(text_board):
    row = replace(text_board.rows[0], total_score=0, mean_score=0.0)
    board = replace(text_board, compare_with="false", rows=(row,))
    actual = decode_records(render_csv(board), "csv")[0]
    assert actual["compare_with"] == "false"
    assert type(actual["total_score"]) is int
    assert type(actual["mean_score"]) is float
    assert actual["total_score"] == actual["mean_score"] == 0
    assert actual["accounting_complete"] is False
    assert actual["exact_cost_usd"] is None
