import pytest

from app.agent.nodes.understand import merge_with_rules, repair_plan
from app.agent.rules import extract_all, extract_budget, extract_diet, extract_open_at
from app.agent.state import NeedsSpec, Plan, SubTask
from app.core.schemas import PlaceSummary
from app.tools.commute import commute_time
from app.tools.cost_compare import cost_compare
from app.tools.outreach import draft_message, schedule_visit, visit_checklist


@pytest.mark.parametrize("text,expected", [
    ("open after 9:30 PM", "21:30"), ("open till 1 am", "00:59"), ("after 10 tonight", "22:00"),
    ("breakfast at 8 am", "08:00"), ("lunch at 1", None), ("until midnight for dinner", "23:59"),
    ("no time here", None),
])
def test_open_at(text, expected):
    assert extract_open_at(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("I'm Jain", "jain"), ("no onion no garlic please", "jain"), ("pure veg only", "pure_veg"),
    ("eggetarian", "egg"), ("chicken biryani", "any"), ("veg thali", "veg"), ("anything good", None),
])
def test_diet(text, expected):
    assert extract_diet(text) == expected


def test_budget_split_per_meal_and_monthly():
    assert extract_budget("dinner under ₹100 and a mess under 3500 per month") == (100, 3500)
    assert extract_budget("within Rs. 80") == (80, None)
    assert extract_budget("budget is 4,000") == (None, 4000)


def test_merge_records_disagreement():
    llm = NeedsSpec(budget_per_meal=1000, open_at="9:30 PM", diet=None)
    needs, src, dis = merge_with_rules(llm, extract_all("under 100 after 9:30 pm, jain"))
    assert (needs.budget_per_meal, needs.open_at, needs.diet) == (100, "21:30", "jain")
    assert any("budget_per_meal" in d for d in dis) and src["diet"] == "rule"


def test_merge_normalises_llm_time():
    needs, _, _ = merge_with_rules(NeedsSpec(open_at="9:30 PM"), {})
    assert needs.open_at == "21:30"


def test_repair_plan_scoping_allowed_only_with_food_subtask():
    needs = NeedsSpec(wants_monthly_plan=True)
    p = Plan(subtasks=[SubTask(kind="find_food", retrieval_query="x"),
                       SubTask(kind="find_mess_plan", retrieval_query="y", apply_hours=False)])
    fixed, _ = repair_plan(p, needs, "dinner and a mess")
    assert fixed.subtasks[1].apply_hours is False  # legit scoping kept
    only_mess = Plan(subtasks=[SubTask(kind="find_mess_plan", retrieval_query="y", apply_hours=False)])
    fixed, fixes = repair_plan(only_mess, needs, "monthly mess plan")
    assert all(s.apply_hours for s in fixed.subtasks) and fixes


def test_cost_compare_math():
    c = cost_compare(3600, 2, 90)
    assert c.meals_eaten == 52 and c.eating_out_total == 4680 and c.monthly_savings == 1080
    assert c.break_even_meals == 40 and "saves" in c.verdict
    worse = cost_compare(3600, 2, 50, skipped_meals_per_week=6)
    assert worse.monthly_savings < 0 and "cheaper" in worse.verdict
    with pytest.raises(ValueError):
        cost_compare(0, 2, 90)


def _place(**kw) -> PlaceSummary:
    base = dict(id=1, name="Test Mess", type="mess", area="Adugodi", lat=12.94, lon=77.6, distance_km=0.5,
                price_min=60, price_max=90, effective_price=60, diet_tags=["veg_only", "jain_available"],
                hours=["19:00-22:00 (dinner)"], contact_whatsapp="+91 98450 12345", synthetic=False)
    return PlaceSummary(**{**base, **kw})


def test_draft_message():
    d = draft_message(_place(), "ask_plan_details", "jain")
    assert "Jain" in d.text and d.whatsapp_link.startswith("https://wa.me/919845012345?text=")
    fake = draft_message(_place(synthetic=True, contact_whatsapp="+91-00000-00001"), "ask_trial_meal")
    assert fake.whatsapp_link is None and "fake" in fake.warning


def test_checklist_and_calendar():
    c = visit_checklist(_place(), ["hygiene"], "jain")
    assert any("water" in i for i in c.items) and any("Jain" in i for i in c.items)
    assert any("trial" in i for i in c.items)
    ev = schedule_visit(_place())
    assert ev.ics.startswith("BEGIN:VCALENDAR") and "SUMMARY:Visit Test Mess" in ev.ics


def test_commute_heuristic():
    e = commute_time(12.9343, 77.6061, 12.9433, 77.6061)  # ~1 km north
    assert e.source == "heuristic" and 1.2 < e.distance_km < 1.4 and 15 <= e.minutes <= 19


def test_merge_drops_implausible_monthly_price():
    """Live-run bug: the LLM copied the Rs 100 per-meal budget into max_monthly_price."""
    llm = NeedsSpec(budget_per_meal=100, max_monthly_price=100, wants_monthly_plan=True)
    needs, _, dis = merge_with_rules(llm, extract_all("dinner under 100 and a monthly mess"))
    assert needs.max_monthly_price is None and needs.budget_per_meal == 100
    assert any("implausible" in d for d in dis)
    needs, _, _ = merge_with_rules(NeedsSpec(budget_per_meal=3500), {})
    assert needs.budget_per_meal is None and needs.max_monthly_price == 3500


def test_schedule_visit_removed_unless_asked():
    p = Plan(subtasks=[SubTask(kind="find_food", retrieval_query="x")], actions=["schedule_visit"])
    fixed, _ = repair_plan(p, NeedsSpec(), "cheap dinner")
    assert "schedule_visit" not in fixed.actions
    fixed, _ = repair_plan(p, NeedsSpec(), "cheap dinner, and schedule a visit")
    assert "schedule_visit" in fixed.actions


@pytest.mark.parametrize("text,expected", [
    ("The thali is home-style, not oily at all.", "pos"),
    ("Hygiene is excellent, never had any stomach issues in a whole semester.", "pos"),
    ("Too oily, tasted of reused oil.", "neg"),
    ("Kitchen is unclean and flies everywhere, never again.", "neg"),
])
def test_sentiment_negation(text, expected):
    from app.core.aspects import tag_sentiment
    assert tag_sentiment(text).value == expected


def test_clean_prose_strips_inline_citations():
    from app.agent.nodes.synthesize import clean_prose
    assert clean_prose("Home-style food [R7]. Clean (R3, R4) kitchen [") == "Home-style food. Clean kitchen"


def test_ungrounded_llm_hard_constraints_are_dropped():
    """Live-run bug: LLM invented diet=veg for a message with no diet words."""
    msg = "Suggest a mess near campus under 4000 a month"
    llm = NeedsSpec(diet="veg", budget_per_meal=150, open_at="21:00", max_monthly_price=4000)
    needs, src, dis = merge_with_rules(llm, extract_all(msg), msg)
    assert needs.diet is None and needs.budget_per_meal is None and needs.open_at is None
    assert needs.max_monthly_price == 4000
    assert sum("not grounded" in d for d in dis) == 3


def test_grounded_llm_values_are_kept():
    msg = "I don't eat meat, want something open late, about 120 per meal, mess around 3.5k"
    llm = NeedsSpec(diet="veg", open_at="22:30", budget_per_meal=120, max_monthly_price=3500)
    needs, src, _ = merge_with_rules(llm, {}, msg)
    assert (needs.diet, needs.open_at, needs.budget_per_meal, needs.max_monthly_price) == ("veg", "22:30", 120, 3500)
    assert src["open_at"] == "llm"


def test_draft_intent_follows_the_users_request():
    from app.agent.nodes.act import message_intent
    assert message_intent("cheap veg lunch, draft a message asking about a trial meal", "canteen", "veg") == "ask_trial_meal"
    assert message_intent("a mess, ask about a trial", "mess", None) == "ask_trial_meal"
    assert message_intent("suggest a mess and draft a message", "mess", "jain") == "ask_plan_details"
    assert message_intent("jain dinner, message the owner", "restaurant", "jain") == "ask_jain_options"
    assert message_intent("ask if they are open till 11", "restaurant", "jain") == "ask_availability"
