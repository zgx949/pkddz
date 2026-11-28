import pytest

from pkddz.store import open_database


@pytest.fixture
def connection(tmp_path):
    database = open_database(tmp_path / "statistics.sqlite")
    yield database
    database.close()
