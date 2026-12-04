"""Load the synthetic seed JSON into SQLite."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from app.core.models import PlaceIn
from app.data.db import transaction
from app.data.repository import add_menu_text_documents, upsert_place
from app.data.seed.generate import OUT_FILE


def read_seed(path: Path = OUT_FILE) -> list[PlaceIn]:
    """Parse and validate the seed file; hidden ``_*`` keys (eval ground truth) are dropped."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [PlaceIn(**{k: v for k, v in r.items() if not k.startswith("_")}) for r in raw]


def load_seed(conn: sqlite3.Connection, path: Path = OUT_FILE) -> dict[str, int]:
    """Upsert all seed places, then derive ``menu_text`` documents. Returns counts."""
    places = read_seed(path)
    created = 0
    with transaction(conn):
        for p in places:
            created += upsert_place(conn, p).created
        menus = add_menu_text_documents(conn)
    return {"places_in_file": len(places), "places_created": created, "menu_docs": menus}
