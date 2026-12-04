"""SQLite connection + schema bootstrap.

Plain ``sqlite3`` (no ORM): the schema is small, queries are explicit and easy to show in
an interview, and there is no extra dependency.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.data.campuses import CAMPUSES

SCHEMA_FILE = Path(__file__).with_name("schema.sql")


def connect(path: Path | str, check_same_thread: bool = True) -> sqlite3.Connection:
    """Open a connection with foreign keys on and ``Row`` results. ``":memory:"`` is allowed.

    ``check_same_thread=False`` is for the API, which serialises all access with a lock.
    """
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """Create tables (idempotent) and upsert the campus reference rows."""
    conn.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
    conn.executemany(
        "INSERT INTO campuses(id, name, lat, lon) VALUES (?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET name=excluded.name, lat=excluded.lat, lon=excluded.lon",
        [(c.id, c.name, c.lat, c.lon) for c in CAMPUSES],
    )
    conn.commit()


def reset_db(path: Path) -> sqlite3.Connection:
    """Delete the DB file (if any) and return a fresh, initialised connection."""
    path.unlink(missing_ok=True)
    conn = connect(path)
    init_db(conn)
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Commit on success, roll back on any exception."""
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
