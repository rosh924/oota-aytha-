from pathlib import Path

import pytest

from app.core.enums import DietTag, PlaceType
from app.data.importers.gform_csv import (
    import_csv, map_headers, parse_diet, parse_location, parse_price_range, parse_type,
)

SAMPLE = Path(__file__).parent / "fixtures" / "gform_sample.csv"


def test_header_mapping():
    m = map_headers(["Timestamp", "Name of the place", "Price per meal (₹)", "Monthly plan price (₹)",
                     "Location (lat, lon or Google Maps link)", "Your review", "Random extra"])
    assert m["Price per meal (₹)"] == "price_per_meal"
    assert m["Monthly plan price (₹)"] == "monthly_plan_price"
    assert m["Location (lat, lon or Google Maps link)"] == "location"
    assert "Random extra" not in m


def test_header_override():
    m = map_headers(["Kya khaate ho?"], {"Kya khaate ho?": "diet_options"})
    assert m == {"Kya khaate ho?": "diet_options"}


@pytest.mark.parametrize("text,expected", [
    ("₹60-120", (60, 120)), ("Rs. 100", (100, 100)), ("around 1,200", (1200, 1200)), ("", None),
])
def test_parse_price(text, expected):
    assert parse_price_range(text) == expected


def test_parse_location():
    assert parse_location("12.9331, 77.6102") == (12.9331, 77.6102)
    assert parse_location("https://www.google.com/maps/@12.9421,77.6071,17z") == (12.9421, 77.6071)
    assert parse_location("14, 3rd Cross, BTM") is None


def test_parse_diet():
    assert parse_diet("Non-veg, Egg") == sorted([DietTag.NON_VEG, DietTag.EGG])
    assert parse_diet("Pure veg only, Jain options") == sorted([DietTag.VEG_ONLY, DietTag.JAIN_AVAILABLE])
    assert DietTag.VEG_ONLY not in parse_diet("Veg, Non veg")


def test_parse_type():
    assert parse_type("Restaurant / Darshini") == PlaceType.RESTAURANT
    assert parse_type("Tiffin service") == PlaceType.TIFFIN
    with pytest.raises(ValueError):
        parse_type("Food truck")


def test_import_sample(conn):
    rep = import_csv(conn, SAMPLE)
    assert rep.rows == 6
    assert rep.places_created == 3 and rep.places_merged == 1
    assert len(rep.errors) == 2  # missing name, unknown type
    assert any("needs geocoding" in w for w in rep.warnings)
    darshini = conn.execute("SELECT * FROM places WHERE name='Test Udupi Darshini'").fetchone()
    assert darshini["synthetic"] == 0 and darshini["source"] == "gform"
    assert darshini["price_per_meal_min"] == 60  # second submission's ₹80 did not overwrite
    n_reviews = conn.execute("SELECT COUNT(*) FROM documents WHERE place_id=? AND doc_type='review'",
                             (darshini["id"],)).fetchone()[0]
    assert n_reviews == 2
    mess = conn.execute("SELECT id FROM places WHERE name='Test Night Mess'").fetchone()
    hours = conn.execute("SELECT opens, closes FROM opening_hours WHERE place_id=?", (mess["id"],)).fetchone()
    assert (hours["opens"], hours["closes"]) == ("19:30", "00:30")


def test_import_dry_run_writes_nothing(conn):
    rep = import_csv(conn, SAMPLE, dry_run=True)
    assert rep.rows == 6 and len(rep.errors) == 2
    assert conn.execute("SELECT COUNT(*) FROM places").fetchone()[0] == 0


def test_unquoted_comma_in_header_is_reported(conn, tmp_path):
    f = tmp_path / "bad.csv"
    f.write_text("Name of the place,Type,Location (lat, lon)\nX Mess,Mess,\"12.93, 77.60\"\n",
                 encoding="utf-8")
    rep = import_csv(conn, f)
    assert rep.places_created == 0 and "column count" in rep.errors[0]
