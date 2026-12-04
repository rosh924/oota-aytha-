from datetime import time

import pytest

from app.core.models import PlaceIn
from app.core.schemas import PlaceFilters
from app.data.repository import upsert_place
from app.data.seed.load import load_seed
from app.retrieval.place_search import effective_price, search_places


@pytest.fixture
def seeded(conn):
    load_seed(conn)
    return conn


def names(res):
    return {p.name for p in res.places}


def test_brief_example_query(seeded):
    res = search_places(seeded, PlaceFilters(diet="jain", budget_per_meal=100, open_at=time(21, 30),
                                             max_distance_km=None))
    got = names(res)
    assert {"Shree Mahaveer Jain Bhojanalaya", "Late Bite Dosa Camp"} <= got
    assert not got & {"Gujarati Thali House", "Satvik Rasoi Tiffins", "Midnight Rolls Corner"}
    near = {n.place.name: n.failed for n in res.near_misses}
    assert near["Gujarati Thali House"] == "budget"
    assert near["Satvik Rasoi Tiffins"] == "hours"


def test_every_result_satisfies_hard_constraints(seeded):
    """Property check over many filter combinations: zero violations."""
    for diet in ("any", "veg", "pure_veg", "jain", "egg"):
        for budget in (None, 60, 100, 150):
            for at in (None, time(8, 0), time(21, 30), time(0, 30)):
                f = PlaceFilters(diet=diet, budget_per_meal=budget, open_at=at, max_distance_km=1.5)
                for p in search_places(seeded, f).places:
                    if diet == "jain":
                        assert "jain_available" in p.diet_tags
                    if diet == "pure_veg":
                        assert "veg_only" in p.diet_tags
                    if budget:
                        assert p.effective_price is not None and p.effective_price <= budget
                    assert p.distance_km <= 1.5


def test_midnight_hours(seeded):
    got = names(search_places(seeded, PlaceFilters(open_at=time(0, 30), max_distance_km=None)))
    assert "Late Bite Dosa Camp" in got           # 18:00-01:00
    assert "Shree Mahaveer Jain Bhojanalaya" not in got


def test_meal_filter(seeded):
    res = search_places(seeded, PlaceFilters(meal="breakfast", place_types=["mess"], max_distance_km=None))
    assert "Sri Lakshmi Students Mess" in names(res)
    assert all(any("breakfast" in h or "all" in h for h in p.hours) for p in res.places)


def test_monthly_plan_filter(seeded):
    res = search_places(seeded, PlaceFilters(place_types=["mess"], needs_monthly_plan=True,
                                             max_monthly_price=3000, max_distance_km=None))
    assert "Annapoorna Home Mess" in names(res)  # 2900 plan
    assert all(min(x.monthly_price for x in p.plans) <= 3000 for p in res.places)


def _mixed_place(**kw) -> PlaceIn:
    base = dict(name="Mixed Kitchen", type="restaurant", area="Adugodi", lat=12.94, lon=77.607,
                price_per_meal_min=50, price_per_meal_max=200, diet_tags=["jain_available", "non_veg"],
                hours=[{"opens": "11:00", "closes": "23:00"}],
                menu=[{"name": "Veg roll", "price": 50, "diet": "veg"},
                      {"name": "Jain thali", "price": 150, "diet": "jain"},
                      {"name": "Chicken roll", "price": 90, "diet": "non_veg"}])
    return PlaceIn(**{**base, **kw})


def test_effective_price_is_diet_aware(conn):
    upsert_place(conn, _mixed_place())
    assert not search_places(conn, PlaceFilters(diet="jain", budget_per_meal=100)).places
    assert names(search_places(conn, PlaceFilters(diet="veg", budget_per_meal=100))) == {"Mixed Kitchen"}
    assert effective_price("any", [], 70) == 70  # no menu -> fall back to place min price


def test_pure_veg_vs_veg(conn):
    upsert_place(conn, _mixed_place())
    assert names(search_places(conn, PlaceFilters(diet="veg"))) == {"Mixed Kitchen"}
    assert not search_places(conn, PlaceFilters(diet="pure_veg")).places


def test_unknown_price_and_coordinates_are_excluded(conn):
    upsert_place(conn, _mixed_place(name="No Price", price_per_meal_min=None, price_per_meal_max=None, menu=[]))
    upsert_place(conn, _mixed_place(name="No Coords", lat=None, lon=None))
    assert "No Price" not in names(search_places(conn, PlaceFilters(budget_per_meal=100)))
    assert "No Price" in names(search_places(conn, PlaceFilters(budget_per_meal=100, include_unknown_price=True)))
    assert "No Coords" not in names(search_places(conn, PlaceFilters(max_distance_km=2)))
    assert "No Coords" in names(search_places(conn, PlaceFilters(max_distance_km=None)))


def test_distance_near_miss_is_reported(seeded):
    res = search_places(seeded, PlaceFilters(diet="jain", budget_per_meal=100, open_at=time(21, 30),
                                             max_distance_km=1.5))
    soft = {n.place.name for n in res.near_misses if n.failed == "distance"}
    assert "Jain Sweets & Snacks" in soft


def test_unknown_campus(conn):
    with pytest.raises(ValueError):
        search_places(conn, PlaceFilters(campus="nowhere"))


def test_monthly_plan_must_match_diet(seeded):
    """Kerala Kitchen sells veg items but its only plan is non-veg: not a mess for a vegetarian."""
    veg = search_places(seeded, PlaceFilters(diet="veg", needs_monthly_plan=True, max_distance_km=None))
    assert "Kerala Kitchen Tiffin Service" not in names(veg)
    assert all(x.diet in ("veg", "jain") for p in veg.places for x in p.plans)
    anyone = search_places(seeded, PlaceFilters(diet="any", needs_monthly_plan=True, max_distance_km=None))
    assert "Kerala Kitchen Tiffin Service" in names(anyone)
    jain = search_places(seeded, PlaceFilters(diet="jain", needs_monthly_plan=True, max_distance_km=None))
    assert jain.places and all(x.diet == "jain" for p in jain.places for x in p.plans)
