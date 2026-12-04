"""Shared fixtures/fakes for agent tests."""

from __future__ import annotations

import json
import re
from datetime import time

from app.agent.llm import ScriptedLLM
from app.agent.runner import FoodAgent
from app.agent.state import NeedsSpec, Plan, PlaceNotes, SubTask
from app.config import Settings
from app.core.timeutils import is_open_at
from app.data.db import connect, init_db
from app.data.seed.load import load_seed
from app.retrieval.embeddings import FakeEmbedder
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.indexer import build_index, load_chunks
from app.retrieval.vector_store import QdrantStore

EXAMPLE = ("I'm a Jain student near CHRIST Central. Need dinner under ₹100, open after 9:30 PM, "
           "and I'm considering a monthly mess. Hygiene matters a lot.")

EXAMPLE_NEEDS = NeedsSpec(diet="jain", diet_is_permanent=True, budget_per_meal=100, open_at="21:30",
                          meal="dinner", priorities=["hygiene"], wants_monthly_plan=True)
EXAMPLE_PLAN = Plan(subtasks=[
    SubTask(kind="find_food", meal="dinner", retrieval_query="clean hygienic kitchen Jain dinner"),
    SubTask(kind="find_mess_plan", place_types=["mess", "tiffin"], retrieval_query="hygienic Jain mess plan",
            apply_hours=False),
], actions=["cost_compare", "draft_message", "visit_checklist"])


def good_synth(system: str, user: str) -> PlaceNotes:
    """Well-behaved fake: one hygiene note citing the first two evidence ids for this place."""
    cites = re.findall(r"^([RTM][\d.]+) \(", user, re.M)[:2]
    return PlaceNotes.model_validate({"aspects": [{"aspect": "hygiene", "sentiment": "mixed",
                                                   "summary": "Reviewers comment on cleanliness [R1].",
                                                   "citations": cites}]})


def bad_synth(system: str, user: str) -> PlaceNotes:
    """Misbehaving fake: cites ids that were never retrieved."""
    note = {"aspect": "hygiene", "sentiment": "pos", "summary": "Spotless.", "citations": ["R99999"]}
    return PlaceNotes.model_validate({"aspects": [note, {**note, "aspect": "taste"}]})


def make_agent(tmp_path, responses: dict, threaded: bool = False, **kw) -> FoodAgent:
    conn = connect(":memory:", check_same_thread=not threaded)
    init_db(conn)
    load_seed(conn)
    store = QdrantStore(":memory:", "t")
    build_index(conn, FakeEmbedder(), store)
    retriever = HybridRetriever(load_chunks(conn), store, FakeEmbedder())
    return FoodAgent(conn, retriever, ScriptedLLM(responses), Settings(), trace_dir=tmp_path, **kw)


def assert_no_violations(conn, answer) -> None:
    """Independent re-check of every recommended place against the parsed hard constraints."""
    n = answer.needs
    for r in answer.results:
        for p in r.places:
            if n.diet == "jain":
                assert "jain_available" in p.diet_tags, p.name
            if n.budget_per_meal and r.subtask.apply_budget:
                assert p.effective_price is not None and p.effective_price <= n.budget_per_meal, p.name
            if n.open_at and r.subtask.apply_hours:
                hh, mm = map(int, n.open_at.split(":"))
                rows = conn.execute("SELECT opens, closes FROM opening_hours WHERE place_id=?", (p.id,)).fetchall()
                assert any(is_open_at(o, c, time(hh, mm)) for o, c in rows), p.name
            if r.subtask.kind == "find_mess_plan":
                assert p.plans, p.name


def all_citations(answer) -> set[str]:
    return {c for r in answer.results for v in r.verdicts for a in v.aspects for c in a.citations}


def evidence_ids(answer) -> set[str]:
    return {e.cite_id for r in answer.results for evs in r.evidence.values() for e in evs}


__all__ = ["EXAMPLE", "EXAMPLE_NEEDS", "EXAMPLE_PLAN", "good_synth", "bad_synth", "make_agent",
           "assert_no_violations", "all_citations", "evidence_ids", "json"]
