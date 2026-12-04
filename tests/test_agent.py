from app.agent.llm import LLMError
from app.agent.nodes.search import coverage, make_grade, make_reformulate
from app.agent.state import NeedsSpec, Plan, SubTask, SubtaskResult
from app.agent.deps import AgentDeps
from app.agent.trace import Tracer
from app.core.schemas import PlaceFilters
from app.memory.profile import get_profile

from tests.agent_helpers import (
    EXAMPLE, EXAMPLE_NEEDS, EXAMPLE_PLAN, all_citations, assert_no_violations, bad_synth, evidence_ids,
    good_synth, make_agent,
)


def test_example_query_end_to_end(tmp_path):
    agent = make_agent(tmp_path, {"NeedsSpec": EXAMPLE_NEEDS, "Plan": EXAMPLE_PLAN, "PlaceNotes": good_synth})
    ans, tracer = agent.ask(EXAMPLE, "u1")
    kinds = [r.subtask.kind for r in ans.results]
    assert kinds == ["find_food", "find_mess_plan"]
    names = {p.name for r in ans.results for p in r.places}
    assert "Shree Mahaveer Jain Bhojanalaya" in names
    assert not names & {"Gujarati Thali House", "Midnight Rolls Corner", "Annapoorna Home Mess"}
    assert_no_violations(agent.conn, ans)
    assert all_citations(ans) and all_citations(ans) <= evidence_ids(ans)
    # the scripted plan also asks for draft_message + visit_checklist, but EXAMPLE never mentions them:
    # repair_plan drops unrequested actions (Phase 5 finding); cost_compare stays (monthly mess considered)
    assert {a.action for a in ans.actions} == {"cost_compare"}
    assert "[R" in ans.markdown and "Sources" in ans.markdown
    nodes = [e.node for e in tracer.events]
    for n in ("parse_needs", "plan", "search_places", "retrieve_evidence", "grade", "synthesize", "guard",
              "cost_compare", "respond"):
        assert n in nodes
    assert tracer.path.exists() and tracer.path.read_text(encoding="utf-8").count("\n") == len(tracer.events)


def test_guard_blocks_fake_citations(tmp_path):
    agent = make_agent(tmp_path, {"NeedsSpec": EXAMPLE_NEEDS, "Plan": EXAMPLE_PLAN, "PlaceNotes": bad_synth})
    ans, tracer = agent.ask(EXAMPLE)
    assert all(p.id != 9999 for r in ans.results for p in r.places)
    assert all(v.place_id != 9999 for r in ans.results for v in r.verdicts)
    assert "R99999" not in all_citations(ans) and "R99999" not in ans.markdown
    assert all(r.guard.retried and r.guard.fallback_places for r in ans.results if r.places)
    assert all_citations(ans) <= evidence_ids(ans)  # fallback citations are real
    assert any(e.node == "guard" and "re-synthesise" in e.summary for e in tracer.events)


def test_survives_total_llm_failure(tmp_path):
    boom = LLMError("model down")
    agent = make_agent(tmp_path, {"NeedsSpec": boom, "Plan": boom, "PlaceNotes": boom})
    ans, _ = agent.ask(EXAMPLE)
    assert ans.needs.diet == "jain" and ans.needs.budget_per_meal == 100 and ans.needs.open_at == "21:30"
    assert any("LLM plan failed" in r for r in ans.plan_repairs)
    assert {r.subtask.kind for r in ans.results} == {"find_food", "find_mess_plan"}
    assert_no_violations(agent.conn, ans)
    assert all_citations(ans) and all_citations(ans) <= evidence_ids(ans)


def test_rules_override_garbled_llm_constraints(tmp_path):
    garbled = EXAMPLE_NEEDS.model_copy(update={"budget_per_meal": 1000, "open_at": "09:30", "diet": "veg"})
    agent = make_agent(tmp_path, {"NeedsSpec": garbled, "Plan": EXAMPLE_PLAN, "PlaceNotes": good_synth})
    ans, _ = agent.ask(EXAMPLE)
    assert (ans.needs.diet, ans.needs.budget_per_meal, ans.needs.open_at) == ("jain", 100, "21:30")
    assert ans.needs_sources["budget_per_meal"] == "rule"
    assert_no_violations(agent.conn, ans)


def test_plan_repair_cannot_drop_hard_constraints(tmp_path):
    sloppy = Plan(subtasks=[SubTask(kind="find_food", retrieval_query="", apply_budget=False, apply_hours=False)],
                  actions=[])
    agent = make_agent(tmp_path, {"NeedsSpec": EXAMPLE_NEEDS, "Plan": sloppy, "PlaceNotes": good_synth})
    ans, _ = agent.ask(EXAMPLE)
    food = ans.results[0]
    assert food.subtask.apply_budget and food.subtask.apply_hours and food.subtask.retrieval_query
    assert [r.subtask.kind for r in ans.results] == ["find_food", "find_mess_plan"]
    assert "cost_compare" in ans.plan.actions
    assert_no_violations(agent.conn, ans)


def test_relaxes_distance_but_not_hard_constraints(tmp_path):
    needs = EXAMPLE_NEEDS.model_copy(update={"max_distance_km": 0.5, "wants_monthly_plan": False})
    plan = Plan(subtasks=[EXAMPLE_PLAN.subtasks[0]], actions=[])
    agent = make_agent(tmp_path, {"NeedsSpec": needs, "Plan": plan, "PlaceNotes": good_synth})
    ans, tracer = agent.ask("Jain dinner under Rs 100 open after 9:30 PM within 500 m")
    r = ans.results[0]
    assert r.relaxations and r.relaxations[0].constraint == "max_distance_km"
    assert len(r.places) >= 2 and "widened the search" in ans.markdown
    assert_no_violations(agent.conn, ans)
    assert any(e.node == "relax_soft" for e in tracer.events)


def test_impossible_request_is_answered_honestly(tmp_path):
    needs = EXAMPLE_NEEDS.model_copy(update={"budget_per_meal": 30, "wants_monthly_plan": False})
    plan = Plan(subtasks=[EXAMPLE_PLAN.subtasks[0]], actions=[])
    agent = make_agent(tmp_path, {"NeedsSpec": needs, "Plan": plan, "PlaceNotes": good_synth})
    ans, _ = agent.ask("Jain dinner under Rs 30 open after 9:30 PM")
    assert ans.results[0].places == []
    assert "Nothing fits" in ans.markdown
    assert ans.results[0].hard_near_misses  # explains what would have to change


def test_impossible_request_without_near_misses_explains_blockers(tmp_path):
    needs = EXAMPLE_NEEDS.model_copy(update={"budget_per_meal": 30, "open_at": "02:00", "wants_monthly_plan": False})
    plan = Plan(subtasks=[EXAMPLE_PLAN.subtasks[0]], actions=[])
    agent = make_agent(tmp_path, {"NeedsSpec": needs, "Plan": plan, "PlaceNotes": good_synth})
    ans, _ = agent.ask("Jain dinner under Rs 30 open at 2 am")
    r = ans.results[0]
    assert r.places == [] and not r.hard_near_misses and r.excluded
    assert "how many fail each one" in ans.markdown and "Nothing fits" in ans.markdown


def test_preferences_persist_and_explicit_message_wins(tmp_path):
    agent = make_agent(tmp_path, {"NeedsSpec": [EXAMPLE_NEEDS, NeedsSpec(), NeedsSpec(diet="any")],
                                  "Plan": Plan(subtasks=[SubTask(kind="find_food", retrieval_query="food")]),
                                  "PlaceNotes": good_synth})
    agent.ask(EXAMPLE, "asha")
    assert get_profile(agent.conn, "asha").diet == "jain"
    ans2, _ = agent.ask("cheap dinner near campus", "asha")
    assert ans2.needs.diet == "jain" and ans2.needs_sources["diet"] == "profile"
    assert "saved preferences" in ans2.markdown
    assert_no_violations(agent.conn, ans2)
    ans3, _ = agent.ask("I want chicken biryani tonight", "asha")
    assert ans3.needs.diet == "any" and not any(x.startswith("diet") for x in ans3.profile_applied)
    assert get_profile(agent.conn, "asha").diet == "jain"  # one-off request doesn't overwrite identity


def test_grade_triggers_reformulation_on_missing_topics(tmp_path):
    agent = make_agent(tmp_path, {})
    deps = AgentDeps(agent.conn, agent.retriever, agent.llm, agent.settings, Tracer())
    from app.retrieval.place_search import search_places
    places = search_places(agent.conn, PlaceFilters(diet="jain", max_distance_km=None)).places[:3]
    work = SubtaskResult(subtask=SubTask(kind="find_food", retrieval_query="food"),
                         filters=PlaceFilters(), places=places, evidence={p.id: [] for p in places})
    state = {"work": work, "needs": NeedsSpec(diet="jain", priorities=["hygiene"]),
             "attempts": {"relax": 0, "reformulate": 0, "synth": 0}, "soft_misses": []}
    assert coverage(work, ["hygiene", "jain"], agent.retriever.chunks)
    assert make_grade(deps)(state)["route"] == "reformulate"
    out = make_reformulate(deps)(state)
    q = out["work"].reformulations[-1]
    assert "hygienic" in q and "onion" in q and out["attempts"]["reformulate"] == 1
    state["attempts"] = {"relax": 0, "reformulate": 2, "synth": 0}
    assert make_grade(deps)(state)["route"] == "synthesize"  # bounded


def test_menu_text_cannot_support_hygiene_claims(tmp_path):
    from app.agent.state import PlaceNotes

    def menu_cite(system, user):
        import re
        menu = re.findall(r"^(M[\d.]+) \(", user, re.M)
        review = re.findall(r"^(R[\d.]+) \(", user, re.M)
        return PlaceNotes.model_validate({"aspects": [
            {"aspect": "hygiene", "sentiment": "pos", "summary": "Clean.", "citations": menu[:1] + review[:1]},
            {"aspect": "value", "sentiment": "pos", "summary": "Cheap thali.", "citations": menu[:1]}]})

    agent = make_agent(tmp_path, {"NeedsSpec": EXAMPLE_NEEDS, "Plan": EXAMPLE_PLAN, "PlaceNotes": menu_cite})
    ans, _ = agent.ask(EXAMPLE)
    for r in ans.results:
        for v in r.verdicts:
            for n in v.aspects:
                if n.aspect != "value":
                    assert not any(c.startswith("M") for c in n.citations)


def test_invented_diet_cannot_block_saved_jain_profile(tmp_path):
    """End-to-end version of the live bug: a Jain user must never get non-Jain messes."""
    follow_up = "Suggest a mess near campus under 4000 a month"
    agent = make_agent(tmp_path, {
        "NeedsSpec": [EXAMPLE_NEEDS, NeedsSpec(diet="veg", wants_monthly_plan=True, max_monthly_price=4000)],
        "Plan": [EXAMPLE_PLAN, Plan(subtasks=[SubTask(kind="find_mess_plan", retrieval_query="mess")])],
        "PlaceNotes": good_synth})
    agent.ask(EXAMPLE, "riya")
    ans, _ = agent.ask(follow_up, "riya")
    assert ans.needs.diet == "jain" and ans.needs_sources["diet"] == "profile"
    places = [p for r in ans.results for p in r.places]
    assert places and all("jain_available" in p.diet_tags for p in places)
