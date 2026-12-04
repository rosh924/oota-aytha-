import json

from app.core.models import PlaceIn
from app.data.repository import add_menu_text_documents, upsert_place


def _place(**kw) -> PlaceIn:
    base = dict(
        name="Test Mess", type="mess", area="Adugodi", lat=12.9425, lon=77.6075,
        price_per_meal_min=60, price_per_meal_max=80, diet_tags=["veg_only", "jain_available"],
        hours=[{"opens": "19:00", "closes": "22:00", "meal": "dinner"}],
        menu=[{"name": "Jain thali", "price": 90, "diet": "jain"}],
        plans=[{"name": "2 meals/day", "meals_per_day": 2, "monthly_price": 3500}],
        documents=[{"doc_type": "review", "text": "Very clean kitchen, tasty food.", "rating": 5},
                   {"doc_type": "tip", "text": "Senior tip: go early."}],
    )
    return PlaceIn(**{**base, **kw})


def test_insert_assigns_cite_ids_and_tags(conn):
    res = upsert_place(conn, _place())
    assert res.created and res.docs_added == 2
    rows = conn.execute("SELECT cite_id, doc_type, aspects, sentiment FROM documents ORDER BY id").fetchall()
    assert [r["cite_id"][0] for r in rows] == ["R", "T"]
    assert "hygiene" in json.loads(rows[0]["aspects"])
    assert rows[0]["sentiment"] == "pos"
    p = conn.execute("SELECT nearest_campus, distance_km FROM places").fetchone()
    assert p["nearest_campus"] == "christ_central" and 0 < p["distance_km"] < 2


def test_merge_keeps_facts_appends_new_review(conn):
    upsert_place(conn, _place())
    res = upsert_place(conn, _place(
        name="test  mess", price_per_meal_min=40, price_per_meal_max=80,
        documents=[{"doc_type": "review", "text": "Very clean kitchen, tasty food.", "rating": 5},
                   {"doc_type": "review", "text": "Portion is small now.", "rating": 3}],
    ))
    assert not res.created
    assert res.docs_added == 1  # duplicate text skipped
    assert any("price_per_meal_min" in c for c in res.conflicts)
    assert conn.execute("SELECT price_per_meal_min FROM places").fetchone()[0] == 60
    assert conn.execute("SELECT COUNT(*) FROM places").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM opening_hours").fetchone()[0] == 1  # not duplicated


def test_merge_fills_missing_coordinates(conn):
    upsert_place(conn, _place(lat=None, lon=None))
    upsert_place(conn, _place(documents=[]))
    p = conn.execute("SELECT lat, nearest_campus FROM places").fetchone()
    assert p["lat"] == 12.9425 and p["nearest_campus"] == "christ_central"


def test_menu_text_documents(conn):
    upsert_place(conn, _place())
    assert add_menu_text_documents(conn) == 1
    assert add_menu_text_documents(conn) == 0  # idempotent
    text = conn.execute("SELECT text, cite_id FROM documents WHERE doc_type='menu_text'").fetchone()
    assert text["cite_id"].startswith("M") and "Jain thali" in text["text"] and "3500" in text["text"]
