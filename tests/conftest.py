from __future__ import annotations

import sqlite3

import pytest

from app.data.db import connect, init_db


@pytest.fixture
def conn() -> sqlite3.Connection:
    c = connect(":memory:")
    init_db(c)
    yield c
    c.close()
