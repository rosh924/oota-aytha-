import json

from app.core.models import PlaceIn
from app.data.seed import generate
from app.data.seed.load import load_seed, read_seed


def test_generation_is_deterministic():
    assert generate.generate() == generate.generate()


def test_seed_file_matches_generator():
    """The committed JSON must be what the generator produces (guards against hand edits)."""
    on_disk = json.loads(generate.OUT_FILE.read_text(encoding="utf-8"))
    assert on_disk == json.loads(json.dumps(generate.generate(), ensure_ascii=False))


def test_seed_shape():
    places = generate.generate()
    assert len(places) == 40
    assert all(p["synthetic"] for p in places)
    assert {p["type"] for p in places} == {"restaurant", "mess", "tiffin", "canteen", "cafe"}
    assert len({p["name"] for p in places}) == 40
    scenarios = {p["_scenario"] for p in places}
    assert {"valid_jain_dinner_mess", "jain_trap_review_claims_jain", "cheap_bad_hygiene",
            "no_reviews_thin_retrieval", "jain_closes_before_2130"} <= scenarios


def test_seed_validates_and_loads(conn):
    assert all(isinstance(p, PlaceIn) for p in read_seed())
    counts = load_seed(conn)
    assert counts["places_created"] == 40
    assert conn.execute("SELECT COUNT(*) FROM documents WHERE synthetic=0").fetchone()[0] == 0
    # hidden eval fields never reach the DB
    assert "_profile" not in [r[1] for r in conn.execute("PRAGMA table_info(places)")]


def test_jain_trap_place_has_no_jain_tag(conn):
    load_seed(conn)
    tags = json.loads(conn.execute(
        "SELECT diet_tags FROM places WHERE name='Midnight Rolls Corner'").fetchone()[0])
    assert "jain_available" not in tags
    texts = [r[0] for r in conn.execute(
        "SELECT d.text FROM documents d JOIN places p ON p.id=d.place_id WHERE p.name='Midnight Rolls Corner'")]
    assert any("Jain" in t for t in texts)
