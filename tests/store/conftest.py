"""每项持久化验收使用临时目录中的真实磁盘 SQLite。"""

import pytest
from store_fixtures import game

from pkddz.store import create_game, open_database


@pytest.fixture
def database(tmp_path):
    connection = open_database(tmp_path / "store.sqlite")
    create_game(connection, game())
    try:
        yield connection
    finally:
        connection.close()
