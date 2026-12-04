"""start_subtask -> search_places -> retrieve_evidence -> grade -> (relax | reformulate | synthesize).

Self-correction is driven by deterministic signals, not by asking the LLM "is this good?":
* no / too few candidates and a *soft* near miss exists -> relax distance (stated in the answer)
* candidates lack evidence about what the user cares about (their priority aspects, Jain
  confirmation) -> reformulate the retrieval query for the missing topics and retrieve again
Hard constraints are never relaxed.
"""

from __future__ import annotations

import re

from app.agent.deps import AgentDeps
from app.agent.state import AgentState, EvidenceRef, Relaxation, SubtaskResult
from app.core.schemas import PlaceFilters
from app.core.timeutils import parse_time
from app.retrieval.bm25 import SYNONYMS
from app.retrieval.place_search import SOFT_CONSTRAINTS, search_places

_JAIN_RE = re.compile(r"jain|satvik|sattvic|onion|garlic", re.I)
TOPIC_TERMS = {
    "hygiene": "clean hygienic kitchen dirty cockroach stomach upset water",
    "taste": "taste tasty homely fresh bland oily",
    "portion": "portion quantity filling refill small plate",
    "value": "price value worth cheap expensive hike",
    "service": "staff service friendly rude slow",
    "jain": "Jain no onion no garlic satvik separate Jain thali",
}


def build_filters(state: AgentState, deps: AgentDeps) -> PlaceFilters:
    needs, st = state["needs"], state["plan"].subtasks[state["cursor"]]
    return PlaceFilters(
        campus=deps.settings.default_campus,
        diet=needs.diet or "any",                                   # diet always applies
        budget_per_meal=needs.budget_per_meal if st.apply_budget else None,
        open_at=parse_time(needs.open_at) if (needs.open_at and st.apply_hours) else None,
        meal=st.meal or (needs.meal if st.kind == "find_food" else None),
        place_types=st.place_types or needs.place_types,
        max_distance_km=needs.max_distance_km or 2.0,
        needs_monthly_plan=st.kind == "find_mess_plan",
        max_monthly_price=needs.max_monthly_price if st.kind == "find_mess_plan" else None,
        prefer_dishes=needs.dishes if st.kind == "find_food" else [],
    )


def make_start_subtask(deps: AgentDeps):
    def start_subtask(state: AgentState) -> dict:
        st = state["plan"].subtasks[state["cursor"]]
        f = build_filters(state, deps)
        deps.tracer.log("start_subtask", f"#{state['cursor'] + 1} {st.kind}: {st.retrieval_query!r}",
                        filters=f)
        return {"work": SubtaskResult(subtask=st, filters=f),
                "attempts": {"relax": 0, "reformulate": 0, "synth": 0}, "soft_misses": []}
    return start_subtask


def make_search(deps: AgentDeps):
    def search(state: AgentState) -> dict:
        work = state["work"].model_copy(deep=True)
        with deps.tracer.timed("search_places") as rec:
            res = search_places(deps.conn, work.filters)
            work.places = res.places[: deps.max_candidates]
            soft = [n for n in res.near_misses if n.failed in SOFT_CONSTRAINTS]
            work.considered, work.excluded = res.considered, dict(res.excluded)
            work.hard_near_misses = [n for n in res.near_misses if n.failed not in SOFT_CONSTRAINTS][:3]
            want = work.filters.prefer_dishes
            if want and work.places and not any(p.matched_dishes for p in work.places):
                work.notes = [n for n in work.notes if not n.startswith("No place here mentions")]
                work.notes.append(f"No place here mentions {', '.join(want)} in its name, menu, reviews or "
                                  "listing yet, so these are simply the nearest that fit.")
            rec["summary"] = (f"{len(res.places)} pass / {res.considered}; showing {len(work.places)}; "
                              f"excluded={res.excluded}; soft near-misses={len(soft)}")
            rec["data"] = {"filters": work.filters, "place_ids": [p.id for p in work.places]}
        return {"work": work, "soft_misses": soft}
    return search


#: authors whose documents are listings (facts), not student opinions
NOT_OPINION = frozenset({"osm"})


def _to_refs(hits) -> list[EvidenceRef]:
    """Evidence for the opinion summary. OpenStreetMap listing notes are dropped: they state a cuisine,
    and a live run showed the model turning one into a hygiene complaint ("no evidence for hygiene")."""
    return [EvidenceRef(cite_id=h.chunk_id, place_id=h.place_id, place_name=h.payload["place_name"],
                        doc_type=h.payload["doc_type"], text=h.text, sentiment=h.payload.get("sentiment"))
            for h in hits if h.payload.get("author_kind") not in NOT_OPINION]


def required_topics(state: AgentState) -> list[str]:
    needs = state["needs"]
    return [*needs.priorities, *(["jain"] if needs.diet == "jain" else [])]


def coverage(work: SubtaskResult, topics: list[str], chunks_by_id: dict) -> dict[int, list[str]]:
    """place_id -> topics with no supporting evidence."""
    missing: dict[int, list[str]] = {}
    for p in work.places:
        ev = work.evidence.get(p.id, [])
        gaps = []
        for t in topics:
            if t == "jain":
                ok = any(_JAIN_RE.search(e.text) for e in ev)
            else:
                ok = any(t in chunks_by_id[e.cite_id].payload["aspects"] for e in ev if e.cite_id in chunks_by_id)
            if not ok:
                gaps.append(t)
        if gaps:
            missing[p.id] = gaps
    return missing


def make_retrieve(deps: AgentDeps):
    def retrieve(state: AgentState) -> dict:
        work = state["work"].model_copy(deep=True)
        ids = [p.id for p in work.places]
        query = work.reformulations[-1] if work.reformulations else work.subtask.retrieval_query
        with deps.tracer.timed("retrieve_evidence") as rec:
            if not ids:
                rec["summary"] = "no candidates, nothing to retrieve"
                return {"work": work}
            aspects = [a for a in state["needs"].priorities]
            new = deps.retriever.search_by_place(query, ids, deps.evidence_per_place, boost_aspects=aspects)
            added = 0
            for pid in ids:
                have = {e.cite_id for e in work.evidence.get(pid, [])}
                fresh = [r for r in _to_refs(new.get(pid, [])) if r.cite_id not in have]
                cap = deps.evidence_per_place + 2 * len(work.reformulations)
                work.evidence[pid] = (work.evidence.get(pid, []) + fresh)[:cap]
                added += len(fresh)
            rec["summary"] = f"query={query!r}: +{added} chunks for {len(ids)} places"
            rec["data"] = {"per_place": {pid: [e.cite_id for e in v] for pid, v in work.evidence.items()}}
        return {"work": work}
    return retrieve


def make_grade(deps: AgentDeps):
    def grade(state: AgentState) -> dict:
        work, att = state["work"], state["attempts"]
        topics = required_topics(state)
        gaps = coverage(work, topics, deps.retriever.chunks)
        pairs = len(work.places) * len(topics)
        missing_pairs = sum(len(v) for v in gaps.values())
        if len(work.places) < 2 and state.get("soft_misses") and att["relax"] < deps.max_relax:
            route, why = "relax", f"only {len(work.places)} candidate(s); soft near-misses exist"
        elif pairs and missing_pairs / pairs > 0.5 and att["reformulate"] < deps.max_reformulate:
            route, why = "reformulate", f"evidence misses {missing_pairs}/{pairs} (place, topic) pairs"
        else:
            route, why = "synthesize", (f"{len(work.places)} candidates; coverage gaps={gaps or 'none'}"
                                        if work.places else "no candidates (hard constraints); answer honestly")
        deps.tracer.log("grade", f"-> {route}: {why}", kind="decision", gaps=gaps, attempts=att)
        return {"route": route}
    return grade


def make_relax(deps: AgentDeps):
    def relax(state: AgentState) -> dict:
        work = state["work"].model_copy(deep=True)
        att = dict(state["attempts"], relax=state["attempts"]["relax"] + 1)
        old = work.filters.max_distance_km or 2.0
        new = next((d for d in deps.distance_steps if d > old), None)
        if new is None:
            deps.tracer.log("relax_soft", "no further soft relaxation available", kind="decision")
            return {"attempts": dict(att, relax=deps.max_relax)}
        work.filters = work.filters.model_copy(update={"max_distance_km": new})
        note = (f"Few places within {old:g} km met all your hard constraints, so I widened the search "
                f"radius to {new:g} km. Diet, budget and timing were not relaxed.")
        work.relaxations.append(Relaxation(constraint="max_distance_km", old=old, new=new, note=note))
        deps.tracer.log("relax_soft", f"max_distance_km {old} -> {new}", kind="decision")
        return {"work": work, "attempts": att}
    return relax


def make_reformulate(deps: AgentDeps):
    def reformulate(state: AgentState) -> dict:
        work = state["work"].model_copy(deep=True)
        att = dict(state["attempts"], reformulate=state["attempts"]["reformulate"] + 1)
        gaps = coverage(work, required_topics(state), deps.retriever.chunks)
        topics = list(dict.fromkeys(t for g in gaps.values() for t in g))
        terms = " ".join(TOPIC_TERMS.get(t, " ".join(SYNONYMS.get(t, (t,)))) for t in topics)
        q = f"{terms}" if att["reformulate"] > 1 else f"{work.subtask.retrieval_query} {terms}"
        work.reformulations.append(q.strip())
        deps.tracer.log("reformulate", f"missing topics {topics} -> {q.strip()!r}", kind="decision")
        return {"work": work, "attempts": att}
    return reformulate
