"""T16 增量 CLI 的真实命令解析、SQLite 公共读取及输出回读辅助。"""

import csv
import json
import re
import sqlite3
from contextlib import closing
from io import StringIO
from pathlib import Path

from typer.testing import CliRunner

from pkddz.cli import app
from pkddz.stats import snapshot_game
from pkddz.store import (
    append_events,
    append_llm_call,
    create_game,
    list_games,
    open_database,
    read_events,
    read_llm_calls,
)

DEMO_PATH = Path(__file__).resolve().parents[2] / "configs/tracks/bot_demo.yaml"


def invoke_cli(arguments, *, env=None):
    return CliRunner().invoke(app, arguments, env=env)


def read_snapshots(path):
    uri = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN")
        return [read_snapshot(connection, game) for game in list_games(connection)]


def read_snapshot(connection, game):
    return snapshot_game(
        game, read_events(connection, game.id), read_llm_calls(connection, game.id)
    )


def decode_records(output, output_format):
    if output_format == "json":
        return json.loads(output)["rows"]
    if output_format == "csv":
        records = list(csv.DictReader(StringIO(output)))
    else:
        lines = output.removesuffix("\n").split("\n")
        fields = table_values(lines[2])
        records = [
            dict(zip(fields, table_values(line), strict=True)) for line in lines[4:]
        ]
    return [decode_record(record) for record in records]


def table_values(line):
    cells = line.removeprefix("| ").removesuffix(" |").split(" | ")
    return [re.sub(r"\\([\\|nr])", markdown_escape, cell) for cell in cells]


def markdown_escape(match):
    return {"\\": "\\", "|": "|", "n": "\n", "r": "\r"}[match.group(1)]


def decode_record(record):
    return {key: json.loads(value) for key, value in record.items()}


def copy_partial(source, target):
    original = read_snapshots(source)
    selected = [item for item in original if item.game.track_id == "bot_demo"]
    with closing(open_database(target)) as connection:
        for index, snapshot in enumerate(selected):
            copy_snapshot(connection, snapshot, incomplete=index == len(selected) - 1)


def copy_snapshot(connection, snapshot, *, incomplete):
    game = snapshot.game
    events = snapshot.events
    if incomplete:
        game = game.model_copy(
            update={"status": "DEALT", "result": None, "finished_at": None}
        )
        events = events[:2]
    create_game(connection, game)
    append_events(
        connection, game.id, [event.model_dump(mode="json") for event in events]
    )
    for call in snapshot.calls:
        append_llm_call(connection, call)
