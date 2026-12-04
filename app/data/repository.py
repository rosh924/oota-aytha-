"""Write/read helpers for places and their documents.

Merge policy for duplicate submissions (same normalised ``name|area``):
* facts already in the DB win; only NULL fields are filled (one student cannot silently
  overwrite another's price/hours; conflicts are reported for manual review),
* hours / menu / plans are added only if the place has none yet,
* documents are appended unless the exact same text already exists for that place.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field

from app.core.aspects import tag_aspects, tag_sentiment
from app.core.enums import CITE_PREFIX, DocType
from app.core.geo import haversine_km
from app.core.models import DocumentIn, MenuItemIn, PlaceIn

_FILLABLE = (
    "address", "lat", "lon", "price_per_meal_min", "price_per_meal_max",
    "contact_whatsapp", "menu_photo_url",
)


@dataclass
class UpsertResult:
    place_id: int
    created: bool
    docs_added: int = 0
    conflicts: list[str] = field(default_factory=list)


def nearest_campus(conn: sqlite3.Connection, lat: float, lon: float) -> tuple[str, float]:
    """Return ``(campus_id, distance_km)`` of the closest campus."""
    rows = conn.execute("SELECT id, lat, lon FROM campuses").fetchall()
    best = min(rows, key=lambda r: haversine_km(lat, lon, r["lat"], r["lon"]))
    return best["id"], round(haversine_km(lat, lon, best["lat"], best["lon"]), 3)


def _insert_document(
    conn: sqlite3.Connection, place_id: int, doc: DocumentIn, synthetic: bool
) -> str:
    aspects = doc.aspects or tag_aspects(doc.text)
    sentiment = doc.sentiment or tag_sentiment(doc.text, doc.rating)
    cur = conn.execute(
        "INSERT INTO documents(place_id, doc_type, text, rating, aspects, sentiment, "
        "author_kind, synthetic, created_at) "
        "VALUES (?,?,?,?,?,?,?,?, COALESCE(?, datetime('now')))",
        (
            place_id, doc.doc_type.value, doc.text.strip(), doc.rating,
            json.dumps([a.value for a in aspects]), sentiment.value,
            doc.author_kind.value, int(synthetic), doc.created_at,
        ),
    )
    doc_id = cur.lastrowid
    cite_id = f"{CITE_PREFIX[doc.doc_type]}{doc_id}"
    conn.execute("UPDATE documents SET cite_id=? WHERE id=?", (cite_id, doc_id))
    return cite_id


def _insert_hours(conn: sqlite3.Connection, place_id: int, p: PlaceIn) -> None:
    conn.executemany(
        "INSERT INTO opening_hours(place_id, weekday, opens, closes, meal) VALUES (?,?,?,?,?)",
        [(place_id, h.weekday, h.opens, h.closes, h.meal.value) for h in p.hours],
    )


def _insert_menu(conn: sqlite3.Connection, place_id: int, p: PlaceIn) -> None:
    conn.executemany(
        "INSERT INTO menu_items(place_id, name, price, diet, meal) VALUES (?,?,?,?,?)",
        [(place_id, m.name, m.price, m.diet.value, m.meal.value) for m in p.menu],
    )


def _insert_plans(conn: sqlite3.Connection, place_id: int, p: PlaceIn) -> None:
    conn.executemany(
        "INSERT INTO meal_plans(place_id, name, meals_per_day, monthly_price, diet, notes) "
        "VALUES (?,?,?,?,?,?)",
        [(place_id, x.name, x.meals_per_day, x.monthly_price, x.diet.value, x.notes)
         for x in p.plans],
    )


_CHILDREN = (
    ("opening_hours", "hours", _insert_hours),
    ("menu_items", "menu", _insert_menu),
    ("meal_plans", "plans", _insert_plans),
)


def _count(conn: sqlite3.Connection, table: str, place_id: int) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE place_id=?", (place_id,)).fetchone()[0]


def upsert_place(conn: sqlite3.Connection, p: PlaceIn) -> UpsertResult:
    """Insert a place with its children, or merge into an existing one (see module doc).

    Does not commit; wrap calls in :func:`app.data.db.transaction`.
    """
    existing = conn.execute("SELECT * FROM places WHERE dedup_key=?", (p.dedup_key,)).fetchone()

    if existing is None:
        campus, dist = (None, None)
        if p.lat is not None and p.lon is not None:
            campus, dist = nearest_campus(conn, p.lat, p.lon)
        cur = conn.execute(
            "INSERT INTO places(module, dedup_key, name, type, area, address, lat, lon, "
            "nearest_campus, distance_km, price_per_meal_min, price_per_meal_max, diet_tags, "
            "contact_whatsapp, menu_photo_url, synthetic, source) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                p.module, p.dedup_key, p.name.strip(), p.type.value, p.area.strip(), p.address,
                p.lat, p.lon, campus, dist, p.price_per_meal_min, p.price_per_meal_max,
                json.dumps(sorted(t.value for t in p.diet_tags)), p.contact_whatsapp,
                p.menu_photo_url, int(p.synthetic), p.source.value,
            ),
        )
        place_id = int(cur.lastrowid)
        for _, _, insert in _CHILDREN:
            insert(conn, place_id, p)
        for d in p.documents:
            _insert_document(conn, place_id, d, p.synthetic)
        return UpsertResult(place_id, created=True, docs_added=len(p.documents))

    # ---- merge into existing place ----
    place_id = int(existing["id"])
    res = UpsertResult(place_id, created=False)
    new = p.model_dump()
    for col in _FILLABLE:
        old_v, new_v = existing[col], new[col]
        if new_v in (None, ""):
            continue
        if old_v in (None, ""):
            conn.execute(f"UPDATE places SET {col}=? WHERE id=?", (new_v, place_id))
        elif old_v != new_v:
            res.conflicts.append(f"{p.name}: {col} kept {old_v!r}, new value {new_v!r} ignored")
    if existing["lat"] is None and p.lat is not None and p.lon is not None:
        campus, dist = nearest_campus(conn, p.lat, p.lon)
        conn.execute("UPDATE places SET nearest_campus=?, distance_km=? WHERE id=?",
                     (campus, dist, place_id))
    old_tags = set(json.loads(existing["diet_tags"]))
    if p.diet_tags and not old_tags:
        conn.execute("UPDATE places SET diet_tags=? WHERE id=?",
                     (json.dumps(sorted(t.value for t in p.diet_tags)), place_id))
    elif p.diet_tags and set(t.value for t in p.diet_tags) != old_tags:
        res.conflicts.append(f"{p.name}: diet_tags kept {sorted(old_tags)}, new {p.diet_tags} ignored")

    for table, attr, insert in _CHILDREN:
        if getattr(p, attr) and _count(conn, table, place_id) == 0:
            insert(conn, place_id, p)

    known = {r[0] for r in conn.execute("SELECT text FROM documents WHERE place_id=?", (place_id,))}
    for d in p.documents:
        if d.text.strip() not in known:
            _insert_document(conn, place_id, d, p.synthetic)
            res.docs_added += 1
    return res


def iter_documents(conn: sqlite3.Connection, module: str | None = None) -> list[sqlite3.Row]:
    """All documents joined with place fields needed for retrieval payloads."""
    sql = (
        "SELECT d.*, p.name AS place_name, p.type AS place_type, p.module, p.area, "
        "p.nearest_campus AS campus, p.diet_tags FROM documents d JOIN places p ON p.id = d.place_id"
    )
    args: tuple = ()
    if module:
        sql += " WHERE p.module = ?"
        args = (module,)
    return conn.execute(sql + " ORDER BY d.id", args).fetchall()


def menu_text_for(conn: sqlite3.Connection, place_id: int) -> str | None:
    """Render a place's structured menu/plans as one text block (indexed as ``menu_text``)."""
    items = conn.execute(
        "SELECT name, price, diet, meal FROM menu_items WHERE place_id=? ORDER BY meal, price",
        (place_id,),
    ).fetchall()
    plans = conn.execute(
        "SELECT name, monthly_price, meals_per_day, diet, notes FROM meal_plans WHERE place_id=?",
        (place_id,),
    ).fetchall()
    if not items and not plans:
        return None
    parts = [f"{r['name']} ({r['diet']}, {r['meal']}) Rs {r['price']:.0f}" for r in items]
    parts += [
        f"Monthly plan '{r['name']}': {r['meals_per_day']} meals/day, {r['diet']}, "
        f"Rs {r['monthly_price']:.0f}/month{'. ' + r['notes'] if r['notes'] else ''}"
        for r in plans
    ]
    return "Menu: " + "; ".join(parts) + "."


def add_menu_text_documents(conn: sqlite3.Connection) -> int:
    """Create a ``menu_text`` document per place that has menu data but no menu doc yet.

    Menus live as structured rows (for filtering) *and* as text (so "paneer", "thali" or
    "Jain thali" are retrievable and citable as ``M…``).
    """
    rows = conn.execute(
        "SELECT id, synthetic FROM places p WHERE NOT EXISTS (SELECT 1 FROM documents d "
        "WHERE d.place_id = p.id AND d.doc_type = 'menu_text')"
    ).fetchall()
    n = 0
    for r in rows:
        text = menu_text_for(conn, r["id"])
        if text:
            _insert_document(conn, r["id"], DocumentIn(doc_type=DocType.MENU_TEXT, text=text,
                                                       author_kind="owner"), bool(r["synthetic"]))
            n += 1
    return n


def add_document(conn: sqlite3.Connection, place_id: int, doc: DocumentIn) -> str:
    """Append one document to an existing place and return its new cite_id. Not synthetic:
    this is the path for real user contributions (e.g. an OCR'd menu). Caller commits."""
    if conn.execute("SELECT 1 FROM places WHERE id=?", (place_id,)).fetchone() is None:
        raise KeyError(f"place {place_id} not found")
    return _insert_document(conn, place_id, doc, synthetic=False)


def add_menu_items(conn: sqlite3.Connection, place_id: int, items: list[MenuItemIn]) -> int:
    """Add structured menu items (each with a diet the *user* chose). These feed the hard
    budget filter, so they are never created from OCR output alone. Caller commits."""
    conn.executemany(
        "INSERT INTO menu_items(place_id, name, price, diet, meal) VALUES (?,?,?,?,?)",
        [(place_id, i.name.strip(), i.price, i.diet.value, i.meal.value) for i in items])
    return len(items)


def place_detail(conn: sqlite3.Connection, place_id: int) -> dict | None:
    """One place with hours, menu, plans and documents (plain dicts, for the API)."""
    row = conn.execute("SELECT * FROM places WHERE id=?", (place_id,)).fetchone()
    if row is None:
        return None
    q = lambda sql: [dict(r) for r in conn.execute(sql, (place_id,)).fetchall()]  # noqa: E731
    place = dict(row)
    place["diet_tags"] = json.loads(place["diet_tags"])
    place["synthetic"] = bool(place["synthetic"])
    docs = q("SELECT cite_id, doc_type, text, rating, aspects, sentiment, author_kind, synthetic, "
             "created_at FROM documents WHERE place_id=? ORDER BY id")
    for d in docs:
        d["aspects"], d["synthetic"] = json.loads(d["aspects"]), bool(d["synthetic"])
    return {"place": place,
            "hours": q("SELECT weekday, opens, closes, meal FROM opening_hours WHERE place_id=? ORDER BY opens"),
            "menu": q("SELECT name, price, diet, meal FROM menu_items WHERE place_id=? ORDER BY price"),
            "plans": q("SELECT name, meals_per_day, monthly_price, diet, notes FROM meal_plans WHERE place_id=?"),
            "documents": docs}
