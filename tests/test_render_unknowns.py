"""Answer rendering with real (OpenStreetMap) places, where price is usually unknown."""

from types import SimpleNamespace

from app.agent.render import comparison_line


def _place(i, name, km, price):
    return SimpleNamespace(id=i, name=name, distance_km=km, effective_price=price)


def test_comparison_line_without_any_prices():
    r = SimpleNamespace(places=[_place(1, "Just Bake", 0.06, None), _place(2, "Lazeez", 0.3, None)], verdicts=[])
    line = comparison_line(r, [])
    assert line == "nearest is Just Bake (0.06 km)."     # no 'cheapest' claim without a known price


def test_comparison_line_ignores_unpriced_places_for_cheapest():
    r = SimpleNamespace(places=[_place(1, "A", 0.1, None), _place(2, "B", 0.4, 120.0), _place(3, "C", 0.9, 90.0)],
                        verdicts=[])
    assert "cheapest is C (from ₹90)" in comparison_line(r, [])
