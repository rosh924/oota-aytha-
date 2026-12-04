"""OpenStreetMap importer: only explicit facts are taken; unknowns stay unknown and fail closed."""

from datetime import time

from app.core.enums import DietReq, DietTag, PlaceType, Source
from app.core.schemas import PlaceFilters
from app.data.importers.osm import area_name, build_query, diet_tags, parse_hours, to_places
from app.data.repository import upsert_place
from app.retrieval.place_search import search_places

CAMPUS = (12.9343, 77.6061)


def _el(i, name, amenity="restaurant", lat=12.9340, lon=77.6100, **tags):
    return {"type": "node", "id": i, "lat": lat, "lon": lon, "tags": {"amenity": amenity, "name": name, **tags}}


DATA = {"elements": [
    {"type": "node", "id": 900, "lat": 12.9331, "lon": 77.6104, "tags": {"place": "neighbourhood", "name": "Sadgunte Palya"}},
    {"type": "node", "id": 901, "lat": 12.9280, "lon": 77.6000, "tags": {"place": "suburb", "name": "Tavarekere"}},
    _el(1, "Adyar Ananda Bhavan", **{"diet:vegetarian": "only", "cuisine": "regional;south_indian", "opening_hours": "Mo-Su 07:00-22:30"}),
    _el(2, "Meghna Biryani", cuisine="biryani", opening_hours="Mo-Fr 12:00-23:00; Sa-Su 12:00-23:30"),
    _el(3, "Cafe Coffee Day", amenity="cafe", opening_hours="24/7"),
    _el(4, "Cafe Coffee Day", amenity="cafe", **{"addr:street": "Hosur Road"}),
    _el(5, "", amenity="fast_food"),
    {"type": "way", "id": 6, "center": {"lat": 12.9290, "lon": 77.6010}, "tags": {"amenity": "fast_food", "name": "Lazeez"}},
    _el(7, "Far Away Dhaba", lat=13.05, lon=77.70),
    _el(9, "Jose Mess", lat=12.9335, lon=77.6095),
    {"type": "node", "id": 8, "lat": 12.934, "lon": 77.610, "tags": {"amenity": "bank", "name": "Some Bank"}},
]}


def test_hours_only_when_same_every_day():
    assert [(h.opens, h.closes) for h in parse_hours("10:00-23:00")] == [("10:00", "23:00")]
    assert [(h.opens, h.closes) for h in parse_hours("Mo-Su 07:30-21:00")] == [("07:30", "21:00")]
    assert [(h.opens, h.closes) for h in parse_hours("08:00-12:00, 17:00-21:00")] == [("08:00", "12:00"), ("17:00", "21:00")]
    assert [(h.opens, h.closes) for h in parse_hours("18:00-24:00")] == [("18:00", "00:00")]
    assert parse_hours("24/7")[0].opens == parse_hours("24/7")[0].closes
    for unknown in ("Mo-Fr 12:00-23:00; Sa-Su 12:00-23:30", "12 Noon to 3:30 PM, 7 PM to 11 PM", "", None):
        assert parse_hours(unknown) == []


def test_diet_only_from_explicit_tags():
    assert diet_tags({"diet:vegetarian": "only"}) == [DietTag.VEG_ONLY]
    assert diet_tags({"diet:vegetarian": "yes"}) == []          # veg options exist: not a veg-only kitchen
    assert diet_tags({"name": "Udupi Bhavan", "cuisine": "south_indian"}) == []  # never guessed from a name
    assert DietTag.JAIN_AVAILABLE in diet_tags({"diet:jain": "yes"})


def test_to_places_maps_types_areas_and_skips():
    res = to_places(DATA, CAMPUS, 2000)
    by = {p.name: p for p in res.places}
    assert set(by) == {"Adyar Ananda Bhavan", "Meghna Biryani", "Cafe Coffee Day", "Cafe Coffee Day (Hosur Road)", "Lazeez", "Jose Mess"}
    assert by["Jose Mess"].type == PlaceType.MESS and by["Jose Mess"].plans == []   # a mess, but no plan known
    assert res.skipped["no name"] == 1 and res.skipped["outside radius"] == 1
    assert by["Lazeez"].type == PlaceType.RESTAURANT and by["Cafe Coffee Day"].type == PlaceType.CAFE
    assert by["Adyar Ananda Bhavan"].area == "S.G. Palya" and by["Lazeez"].area == "Tavarekere"
    assert all(p.source == Source.OSM and not p.synthetic and p.price_per_meal_min is None for p in res.places)
    assert by["Meghna Biryani"].hours == []                    # day-specific hours: unknown
    assert "biryani" in by["Meghna Biryani"].documents[0].text   # cuisine becomes a citable listing note
    assert "around:2000" in build_query(*CAMPUS, 2000)


def test_unknown_facts_fail_closed(conn):
    for p in to_places(DATA, CAMPUS, 2000).places:
        upsert_place(conn, p)
    names = lambda f: {x.name for x in search_places(conn, f).places}  # noqa: E731
    assert "Meghna Biryani" in names(PlaceFilters(diet=DietReq.ANY))
    assert names(PlaceFilters(diet=DietReq.VEG)) == {"Adyar Ananda Bhavan"}      # only explicit veg evidence
    assert names(PlaceFilters(budget_per_meal=150)) == set()                     # no prices known
    assert names(PlaceFilters(open_at=time(21, 30))) == {"Adyar Ananda Bhavan", "Cafe Coffee Day"}
    assert search_places(conn, PlaceFilters(budget_per_meal=150)).excluded["budget"] == 6


def test_reimport_is_idempotent(conn):
    for _ in range(2):
        for p in to_places(DATA, CAMPUS, 2000).places:
            upsert_place(conn, p)
    assert conn.execute("SELECT count(*) FROM places").fetchone()[0] == 6
    assert conn.execute("SELECT count(*) FROM documents").fetchone()[0] == 2


def test_area_names_are_coarse_and_local():
    assert area_name("Sadgunte Palya") == "S.G. Palya"
    assert area_name("Koramangala 7th Block") == "Koramangala"
    assert area_name("Jayanagar 4T Block") == "Jayanagar"
    assert area_name("BTM Layout 2nd Stage") == "BTM Layout"
    assert area_name("JP Nagar 3rd Phase") == "JP Nagar"
    assert area_name("Domlur 1st Stage") == "Domlur"
    assert area_name("Tavarekere") == "Tavarekere"


def test_matched_counts_places_beyond_the_limit(conn):
    for p in to_places(DATA, CAMPUS, 2000).places:
        upsert_place(conn, p)
    res = search_places(conn, PlaceFilters(limit=2))
    assert len(res.places) == 2 and res.matched == 6 and res.considered == 6
