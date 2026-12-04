from datetime import time

import pytest
from pydantic import ValidationError

from app.core.aspects import tag_aspects, tag_sentiment
from app.core.enums import Aspect, Sentiment
from app.core.geo import haversine_km
from app.core.models import OpeningHoursIn, PlaceIn
from app.core.timeutils import is_open_at, parse_time


@pytest.mark.parametrize("text,expected", [
    ("21:30", time(21, 30)), ("9:30 PM", time(21, 30)), ("9 pm", time(21, 0)),
    ("9.30pm", time(21, 30)), ("12 AM", time(0, 0)), ("12:15 pm", time(12, 15)),
    ("7:00 A.M.", time(7, 0)), ("midnight", time(0, 0)), ("00:30", time(0, 30)),
])
def test_parse_time(text, expected):
    assert parse_time(text) == expected


@pytest.mark.parametrize("bad", ["25:00", "13 pm", "late", ""])
def test_parse_time_rejects(bad):
    with pytest.raises(ValueError):
        parse_time(bad)


def test_is_open_normal_window():
    assert is_open_at("19:00", "22:30", time(21, 30))
    assert not is_open_at("19:00", "22:30", time(22, 30))  # close time is exclusive
    assert not is_open_at("19:30", "21:15", time(21, 30))


def test_is_open_crosses_midnight():
    assert is_open_at("18:00", "01:00", time(23, 59))
    assert is_open_at("18:00", "01:00", time(0, 30))
    assert not is_open_at("18:00", "01:00", time(1, 0))
    assert not is_open_at("18:00", "01:00", time(12, 0))


def test_haversine_known_distance():
    # roughly 1 degree of latitude = 111.2 km
    assert haversine_km(12.0, 77.0, 13.0, 77.0) == pytest.approx(111.2, abs=0.2)
    assert haversine_km(12.93, 77.6, 12.93, 77.6) == 0


def test_aspect_tagging():
    assert Aspect.HYGIENE in tag_aspects("Saw a cockroach near the counter")
    assert Aspect.HYGIENE in tag_aspects("Got a stomach upset twice")
    # word boundaries: 'breakfast' must not trigger service ('fast'), 'chocolate' not 'late'
    assert Aspect.SERVICE not in tag_aspects("Breakfast had chocolate dosa")
    assert set(tag_aspects("Cheap and tasty, friendly aunty")) >= {Aspect.VALUE, Aspect.TASTE, Aspect.SERVICE}


def test_sentiment():
    assert tag_sentiment("dirty place, never again") == Sentiment.NEG
    assert tag_sentiment("clean and tasty") == Sentiment.POS
    assert tag_sentiment("tasty but dirty") == Sentiment.MIXED
    assert tag_sentiment("dirty place", rating=5) == Sentiment.POS  # rating wins


def test_hours_normalised():
    h = OpeningHoursIn(opens="7:30 pm", closes="12:30 AM")
    assert (h.opens, h.closes) == ("19:30", "00:30")


def _place(**kw):
    base = dict(name="X Mess", type="mess", area="Adugodi")
    return PlaceIn(**{**base, **kw})


def test_place_rejects_veg_only_with_egg():
    with pytest.raises(ValidationError):
        _place(diet_tags=["veg_only", "egg"])


def test_place_rejects_half_coordinates():
    with pytest.raises(ValidationError):
        _place(lat=12.9)


def test_place_rejects_inverted_price():
    with pytest.raises(ValidationError):
        _place(price_per_meal_min=100, price_per_meal_max=50)


def test_dedup_key_normalises():
    assert _place(name="Sri  Mess", area="S.G. Palya").dedup_key == _place(name="sri mess", area="S G Palya").dedup_key
