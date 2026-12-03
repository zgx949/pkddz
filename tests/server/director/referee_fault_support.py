"""T24 故障专测：真实 ASGI WebSocket、SQLite 原始列字节与多局事实。"""

import json
import sqlite3
import struct
from contextlib import closing

from starlette.websockets import WebSocket
from tests.server.director.referee_support import initial_events

from pkddz.store import GameRecord, append_events, create_game, open_database


def raw_events(database):
    with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
        connection.text_factory = bytes
        rows = connection.execute(
            "SELECT game_id,seq,type,payload_json,ts,game_clock_ms "
            "FROM events ORDER BY game_id,seq"
        ).fetchall()
    return b"".join(_row(row) for row in rows)


def _row(row):
    return b"".join(_column(value) for value in row)


def _column(value):
    if isinstance(value, bytes):
        return b"s" + struct.pack(">Q", len(value)) + value
    return b"i" + struct.pack(">q", value)


def add_game(database, game_id):
    with closing(open_database(database)) as connection:
        create_game(
            connection,
            GameRecord(
                id=game_id,
                track_id="track",
                deal_id="deal",
                perm_idx=0,
                seat_map={"0": "a", "1": "b", "2": "c"},
            ),
        )
        events = [
            item.model_copy(update={"game_id": game_id}) for item in initial_events()
        ]
        append_events(
            connection, game_id, [item.model_dump(mode="json") for item in events]
        )


def asgi_socket(send):
    async def receive():
        return {"type": "websocket.connect"}

    return WebSocket(
        {
            "type": "websocket",
            "path": "/ws/sync",
            "headers": [],
            "query_string": b"",
            "client": ("127.0.0.1", 1),
            "server": ("127.0.0.1", 2),
            "scheme": "ws",
            "subprotocols": [],
        },
        receive,
        send,
    )


class Frames:
    """真实 ASGI send 收集器，不替换 WebSocket 状态机。"""

    def __init__(self):
        """存储仅本连接可见的 JSON 数据帧。"""
        self.messages = []

    async def send(self, frame):
        """收集已实际发送的数据帧。"""
        if frame["type"] == "websocket.send":
            self.messages.append(json.loads(frame["text"]))
