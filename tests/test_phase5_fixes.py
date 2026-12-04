"""Fixes found by the Phase 5 eval and the first live run on real OpenStreetMap data."""

from types import SimpleNamespace

from app.agent.nodes.search import _to_refs, build_filters
from app.agent.nodes.understand import repair_plan
from app.agent.rules import extract_all, extract_diet, extract_meal
from app.agent.state import NeedsSpec, Plan, PlaceNotes, SubTask
from app.core.dishes import dishes_in, extract_dishes
from app.core.schemas import PlaceFilters
from app.data.importers.osm import to_places
from app.data.repository import upsert_place
from app.retrieval.place_search import search_places

from tests.agent_helpers import EXAMPLE, EXAMPLE_NEEDS, EXAMPLE_PLAN, good_synth, make_agent
from tests.test_import_osm import CAMPUS, DATA


def test_meal_is_parsed_by_rules():
    assert extract_meal("Cheap veg lunch near campus under 80 rupees") == "lunch"
    assert extract_meal("Today I want chicken biryani for dinner") == "dinner"
    assert extract_meal("Breakfast place open at 8 am") == "breakfast"
    assert extract_meal("Eggetarian snacks under 60") == "snacks"
    assert extract_meal("Lunch or dinner, whichever") == "lunch"     # first mentioned wins
    assert extract_meal("Anything open at midnight near campus?") is None


def test_meal_rule_overrides_an_empty_llm_parse(tmp_path):
    agent = make_agent(tmp_path, {"NeedsSpec": NeedsSpec(), "Plan": Plan(subtasks=[
        SubTask(kind="find_food", retrieval_query="good food")]), "PlaceNotes": good_synth})
    ans, _ = agent.ask("Veg dinner near campus", "u1")
    assert ans.needs.meal == "dinner" and ans.results[0].filters.meal == "dinner"


def test_egg_friendly_parses_but_no_eggs_does_not():
    assert extract_diet("Egg-friendly mess with a monthly plan") == "egg"
    assert extract_diet("veg, eggs are fine") == "egg"
    assert extract_diet("I am vegetarian, I don't eat eggs") == "veg"   # never loosened to egg


def test_dishes_match_both_sides():
    assert extract_dishes("Today I want chicken biryani for dinner") == ["biryani", "chicken"]
    assert extract_dishes("Cheap veg lunch") == []
    assert dishes_in("OpenStreetMap listing: X is a restaurant serving regional, biryani.", ["biryani"]) == ["biryani"]
    assert dishes_in("Pizza Hut", ["dosa"]) == []


def test_dish_preference_reorders_but_never_excludes(conn):
    for p in to_places(DATA, CAMPUS, 2000).places:
        upsert_place(conn, p)
    plain = search_places(conn, PlaceFilters())
    pref = search_places(conn, PlaceFilters(prefer_dishes=["biryani"]))
    assert {p.name for p in pref.places} == {p.name for p in plain.places} and pref.matched == plain.matched
    assert pref.places[0].name == "Meghna Biryani" and pref.places[0].matched_dishes == ["biryani"]
    assert plain.places[0].name != "Meghna Biryani"            # it is not the nearest
    assert all(not p.matched_dishes for p in pref.places[1:])


def test_dishes_flow_into_food_filters_only():
    needs = NeedsSpec(dishes=["biryani"], wants_monthly_plan=True)
    plan = Plan(subtasks=[SubTask(kind="find_food", retrieval_query="x"),
                          SubTask(kind="find_mess_plan", retrieval_query="y", apply_hours=False)])
    deps = SimpleNamespace(settings=SimpleNamespace(default_campus="christ_central"))
    state = {"needs": needs, "plan": plan, "cursor": 0}
    assert build_filters(state, deps).prefer_dishes == ["biryani"]
    assert build_filters({**state, "cursor": 1}, deps).prefer_dishes == []


def test_osm_listings_are_not_opinion_evidence():
    hit = lambda kind: SimpleNamespace(chunk_id="T1", place_id=1, text="listing", payload={  # noqa: E731
        "place_name": "X", "doc_type": "tip", "author_kind": kind})
    assert _to_refs([hit("osm")]) == []
    assert len(_to_refs([hit("student")])) == 1


def test_repair_drops_unrequested_actions():
    needs = NeedsSpec(requested_actions=[])
    plan = Plan(subtasks=[SubTask(kind="find_food", retrieval_query="x")],
                actions=["visit_checklist", "cost_compare", "draft_message"])
    p, fixes = repair_plan(plan, needs, "Pure veg place with a hygienic kitchen for lunch")
    assert p.actions == [] and len([f for f in fixes if f.startswith("removed")]) == 3
    p, _ = repair_plan(plan, needs, "Non-veg lunch, and draft a WhatsApp message to the best one")
    assert p.actions == ["draft_message"]
    p, _ = repair_plan(plan, NeedsSpec(wants_monthly_plan=True), "Suggest a mess under 4000 a month")
    assert p.actions == ["cost_compare"]                       # implied by a monthly plan


def test_guard_drops_no_evidence_notes(tmp_path):
    import re

    def absent(system, user):
        cites = re.findall(r"^([RTM][\d.]+) \(", user, re.M)[:1]
        return PlaceNotes.model_validate({"aspects": [
            {"aspect": "hygiene", "sentiment": "neg", "summary": "No evidence for hygiene.", "citations": cites},
            {"aspect": "taste", "sentiment": "pos", "summary": "Tasty and fresh.", "citations": cites}]})

    agent = make_agent(tmp_path, {"NeedsSpec": EXAMPLE_NEEDS, "Plan": EXAMPLE_PLAN, "PlaceNotes": absent})
    ans, _ = agent.ask(EXAMPLE, "u1")
    notes = [n for r in ans.results for v in r.verdicts for n in v.aspects]
    assert notes and not any("No evidence" in n.summary for n in notes)
    assert not any("hygiene concerns" in (v.caveat or "") for r in ans.results for v in r.verdicts)


def test_extract_all_reports_new_fields():
    r = extract_all("Biryani for dinner near S.G. Palya")
    assert r["meal"] == "dinner" and r["dishes"] == ["biryani"]


def test_related_cuisine_ranks_but_card_shows_the_real_term(conn):
    from app.data.importers.osm import to_places as tp
    data = {"elements": [*DATA["elements"], {"type": "node", "id": 50, "lat": 12.9360, "lon": 77.6120,
            "tags": {"amenity": "restaurant", "name": "Udupi Grand", "cuisine": "south_indian"}}]}
    for p in tp(data, CAMPUS, 2000).places:
        upsert_place(conn, p)
    top = search_places(conn, PlaceFilters(prefer_dishes=["dosa"])).places[0]
    assert top.name in ("Udupi Grand", "Adyar Ananda Bhavan") and top.matched_dishes == ["south indian"]


def test_serves_during_meal_windows():
    from app.core.timeutils import serves_during
    assert not serves_during("08:00", "18:00", "dinner")       # the eval's Campus Corner Canteen case
    assert serves_during("08:00", "18:00", "lunch") and serves_during("08:00", "18:00", "breakfast")
    assert serves_during("18:00", "02:00", "dinner")           # crosses midnight
    assert not serves_during("23:00", "04:00", "dinner")        # late-night only
    assert serves_during("00:00", "00:00", "dinner")            # 24 hours
    assert not serves_during("10:30", "12:00", "breakfast") and not serves_during("10:30", "12:00", "lunch")
    assert serves_during("08:00", "18:00", "all")


def test_meal_filter_excludes_every_meal_rows_outside_the_meal(conn):
    from app.core.models import OpeningHoursIn, PlaceIn
    from app.core.enums import PlaceType, Source
    mk = lambda name, o, c, meal="all": PlaceIn(name=name, type=PlaceType.CANTEEN, area="S.G. Palya", lat=12.934,  # noqa: E731
        lon=77.610, hours=[OpeningHoursIn(opens=o, closes=c, meal=meal)], synthetic=False, source=Source.OSM)
    for p in (mk("Day Canteen", "08:00", "18:00"), mk("Night Kitchen", "18:00", "23:30"),
              mk("Dinner Only", "19:00", "22:00", "dinner")):
        upsert_place(conn, p)
    from app.core.enums import Meal
    names = lambda meal: {x.name for x in search_places(conn, PlaceFilters(meal=meal)).places}  # noqa: E731
    assert names(Meal.DINNER) == {"Night Kitchen", "Dinner Only"}
    assert names(Meal.LUNCH) == {"Day Canteen"}
    assert search_places(conn, PlaceFilters(meal=Meal.DINNER)).excluded["hours"] == 1
