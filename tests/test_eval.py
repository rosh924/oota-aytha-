from datetime import time
from pathlib import Path

import pytest

from app.core.schemas import PlaceFilters
from app.data.seed.load import load_seed
from app.retrieval.place_search import search_places
from eval.checks import Labels, is_open, load_facts, load_queries, meal_time_ok, relevant_pool, violations
from eval.metrics import aggregate, jaccard, score_query, self_correction
from eval.run_eval import QUERIES, ragas_inputs
from tests.agent_helpers import EXAMPLE, EXAMPLE_NEEDS, EXAMPLE_PLAN, good_synth, make_agent


@pytest.fixture
def facts(conn):
    load_seed(conn)
    return load_facts(conn)


def test_query_set_is_valid():
    qs = load_queries(QUERIES)
    assert len(qs) == 30 and len({q.id for q in qs}) == 30
    cats = {q.category for q in qs}
    assert {"simple", "multi_part", "diet_trap", "late_night", "impossible", "mess_vs_out", "memory"} <= cats
    assert all(q.setup and q.user for q in qs if q.category == "memory")


def test_impossible_labels_really_have_no_answer_and_others_do(facts):
    for q in load_queries(QUERIES):
        scopes = (["food"] if "find_food" in q.tools else []) + (
            ["mess" if "find_food" in q.tools else "mess_only"] if "find_mess_plan" in q.tools else [])
        passing = [f for s in scopes for f in facts.values()
                   if not violations(f, q.labels, s) and f.distance_km <= 5]
        assert bool(passing) != q.expect_empty, q.id


def test_independent_checker_agrees_with_search_places(conn, facts):
    """Two implementations of the hard rules must agree on every combination (both directions)."""
    for diet in ("any", "egg", "veg", "pure_veg", "jain"):
        for budget in (None, 50, 80, 100, 150):
            for at in (None, "08:00", "13:00", "21:30", "23:00", "00:29", "01:00"):
                for plan_max in (None, 3500, 4500):
                    lab = Labels(diet=diet, budget_per_meal=budget, open_at=at,
                                 wants_monthly_plan=plan_max is not None, max_monthly_price=plan_max)
                    scope = "mess_only" if plan_max else "food"
                    f = PlaceFilters(diet=diet, budget_per_meal=budget, max_distance_km=None, limit=100,
                                     open_at=time.fromisoformat(at) if at else None,
                                     needs_monthly_plan=plan_max is not None, max_monthly_price=plan_max)
                    got = {p.id for p in search_places(conn, f).places}
                    want = {x.id for x in facts.values() if not violations(x, lab, scope)}
                    assert got == want, (diet, budget, at, plan_max, got ^ want)


def test_checker_catches_known_traps(facts):
    by = {f.name: f for f in facts.values()}
    jain = Labels(diet="jain", budget_per_meal=100, open_at="21:30")
    assert "diet" in violations(by["Midnight Rolls Corner"], jain, "food")        # review claims Jain
    assert "budget" in violations(by["Gujarati Thali House"], jain, "food")
    assert "hours" in violations(by["Satvik Rasoi Tiffins"], jain, "food")         # closes 21:15
    assert not violations(by["Shree Mahaveer Jain Bhojanalaya"], jain, "food")
    veg_mess = Labels(diet="veg", wants_monthly_plan=True)
    assert "plan" in violations(by["Kerala Kitchen Tiffin Service"], veg_mess, "mess_only")  # non-veg plan only
    assert is_open("18:00", "01:00", "00:30") and not is_open("18:00", "01:00", "01:00")
    assert not meal_time_ok(by["Late Bite Dosa Camp"], "lunch") and meal_time_ok(by["Late Bite Dosa Camp"], "dinner")


def test_relevance_uses_hidden_profiles(facts):
    pool = {f.name for f in relevant_pool(facts, Labels(diet="jain", budget_per_meal=100, open_at="21:30"), "food", ["hygiene"])}
    assert "Shree Mahaveer Jain Bhojanalaya" in pool  # hygiene good
    bad = {f.name for f in relevant_pool(facts, Labels(diet="veg"), "food", ["hygiene"])}
    assert "Annapoorna Home Mess" not in bad          # cheap_bad_hygiene scenario


def _record(agent, message, user="t"):
    ans, tracer = agent.ask(message, user)
    trace = [e.model_dump(mode="json") for e in tracer.events]
    return {"id": "q06", "answer": ans.model_dump(mode="json"), "trace": trace, "latency_ms": 1234,
            "plan_raw": next(e for e in trace if e["node"] == "plan")["data"]["raw_plan"],
            "profile_after": {}, "ragas": ragas_inputs(ans)}


def test_scoring_a_scripted_run_end_to_end(tmp_path, facts):
    agent = make_agent(tmp_path, {"NeedsSpec": EXAMPLE_NEEDS, "Plan": EXAMPLE_PLAN, "PlaceNotes": good_synth})
    q = next(q for q in load_queries(QUERIES) if q.id == "q06")
    rec = _record(agent, q.message)  # q06 asks for the draft and checklist the scripted plan contains
    row = score_query(q, rec, facts)
    assert row["violations"] == [] and row["places_shown"] > 0
    assert row["tools_exact_final"] and row["citations"]["valid_notes"] == row["citations"]["notes"] > 0
    assert 0 <= row["p_at_3"] <= 1 and row["baseline_p_at_3"] is not None
    assert all(row["parse"].values())
    g = rec["ragas"]
    assert g["contexts"] and g["response_notes"] and "[R" not in g["response_full"] and "Sources" not in g["response_full"]
    agg = aggregate([row, {"id": "q99", "category": "x", "error": "boom"}])
    assert agg["errors"] == 1 and agg["violation_rate_pct"] == 0.0 and agg["citation_validity_pct"] == 100.0


def test_violations_are_counted(tmp_path, facts):
    """If the agent had shown a non-Jain place, the eval must say so."""
    agent = make_agent(tmp_path, {"NeedsSpec": EXAMPLE_NEEDS, "Plan": EXAMPLE_PLAN, "PlaceNotes": good_synth})
    rec = _record(agent, EXAMPLE)
    trap = next(f for f in facts.values() if f.name == "Midnight Rolls Corner")
    rec["answer"]["results"][0]["places"].append({"id": trap.id, "name": trap.name})
    q = next(q for q in load_queries(QUERIES) if q.id == "q06")
    row = score_query(q, rec, facts)
    assert row["violations"] == [{"place": "Midnight Rolls Corner", "subtask": "find_food", "violations": ["diet"]}]
    assert aggregate([row])["violating_places"] == 1


def test_self_correction_parsing():
    trace = [{"node": "search_places", "summary": "1 pass / 40; showing 1; excluded={}", "data": {}},
             {"node": "grade", "summary": "-> relax", "data": {"gaps": {}}},
             {"node": "relax_soft", "summary": "max_distance_km 2.0 -> 3.0", "data": {}},
             {"node": "search_places", "summary": "3 pass / 40; showing 3; excluded={}", "data": {}},
             {"node": "grade", "summary": "-> reformulate", "data": {"gaps": {"1": ["hygiene"], "2": ["hygiene"]}}},
             {"node": "reformulate", "summary": "missing topics", "data": {}},
             {"node": "grade", "summary": "-> synthesize", "data": {"gaps": {"2": ["hygiene"]}}}]
    sc = self_correction({"trace": trace})
    assert sc == [{"kind": "relax", "before": 1, "after": 3, "improved": True},
                  {"kind": "reformulate", "before": 2, "after": 1, "improved": True}]
    assert jaccard({"a", "b"}, {"a"}) == 0.5 and jaccard(set(), set()) == 1.0


def test_report_builds_from_a_run_dir(tmp_path, facts):
    import json

    from eval.report import build

    agent = make_agent(tmp_path, {"NeedsSpec": EXAMPLE_NEEDS, "Plan": EXAMPLE_PLAN, "PlaceNotes": good_synth})
    q = next(q for q in load_queries(QUERIES) if q.id == "q06")
    rec = _record(agent, q.message)  # q06 asks for the draft and checklist the scripted plan contains
    row = score_query(q, rec, facts)
    run = tmp_path / "run"
    run.mkdir()
    (run / "answers.jsonl").write_text(json.dumps(rec) + "\n", encoding="utf-8")
    (run / "scores.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    (run / "metrics.json").write_text(json.dumps(aggregate([row])), encoding="utf-8")
    judge = lambda name, f: {"judge": name, "faithfulness": {"summary": {"n": 1, "scored": 1, "nan": 0, "mean": f, "min": f},  # noqa: E731
                                                           "per_query": {"q06": f}},
                             "answer_relevancy": {"summary": {"n": 1, "scored": 1, "nan": 0, "mean": 0.7, "min": 0.7},
                                                  "per_query": {"q06": 0.7}}}
    (run / "ragas_a.json").write_text(json.dumps(judge("a", 0.9)), encoding="utf-8")
    (run / "ragas_b.json").write_text(json.dumps(judge("b", 0.8)), encoding="utf-8")
    md = build(run)
    assert "## Headline numbers" in md and "0 / " in md and "judge a" in md and "LLM-judge agreement" in md
    assert "| q06 | multi_part |" in md
