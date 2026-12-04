"""synthesize (LLM, one call per place, aspect-wise with citations) -> guard.

Per-place synthesis: in live runs qwen2.5:7b, given all candidates' reviews in one prompt,
repeatedly attached one place's reviews to another. One small call per place, showing
only that place's evidence, makes cross-place citation impossible by construction, and
costs about the same total time (output length is the same).

The guard is deterministic and runs after every synthesis:
* re-runs the hard-constraint search and drops anything that no longer passes,
* drops citations not in that place's retrieved evidence, and aspect notes left uncited,
* strips citation-like text from LLM prose (citations are rendered from structured fields),
* re-synthesises only the places with serious problems, once; then falls back to quotes,
* gives every candidate a verdict.
There is no free-text LLM comparison: the comparison line is built from checked notes.
"""

from __future__ import annotations

import re

from app.agent import prompts
from app.agent.deps import AgentDeps
from app.agent.llm import LLMError
from app.agent.state import (
    AgentState, AspectNote, EvidenceRef, GuardReport, PlaceNotes, PlaceVerdict, Synthesis,
)
from app.core.aspects import aspect_scores, tag_sentiment
from app.core.schemas import PlaceSummary
from app.retrieval.place_search import search_places

ASPECT_ORDER = ["hygiene", "taste", "portion", "value", "service"]
_SENTS = re.compile(r"(?<=[.!?])\s+")
_NO_EVIDENCE = re.compile(r"\bno (?:evidence|information|info|mention|data|details|reviews?)\b|not mentioned|"
                          r"(?:does not|doesn'?t|do not|don'?t) mention|not (?:specified|available|provided)", re.I)
_CITE_TEXT = re.compile(r"\s*\[[^\]]*\]?|\s*\(\s*[RTM]\d[\d.,\sRTM]*\)")


def clean_prose(text: str) -> str:
    """Remove citation-like fragments the LLM put into prose ('... [R7]', '[ ', '(R3, R4)')."""
    return re.sub(r"\s{2,}", " ", _CITE_TEXT.sub("", text)).strip()


def _place_line(p: PlaceSummary) -> str:
    return f"place_id={p.id} | {p.name} | {p.type} | {p.area} | diet tags: {', '.join(p.diet_tags)}"


def _evidence_block(evs: list[EvidenceRef]) -> str:
    return "\n".join(f"{e.cite_id} ({e.doc_type}): {e.text}" for e in evs) or "(no reviews)"


def extractive_verdict(place: PlaceSummary, evidence: list[EvidenceRef], priorities: list[str]) -> PlaceVerdict:
    """LLM-free fallback: per aspect, quote the review sentence most *about* that aspect."""
    reviews = [e for e in evidence if e.doc_type in ("review", "tip")]
    if not reviews:
        return PlaceVerdict(place_id=place.id, verdict="No student reviews yet; facts only.",
                            caveat="Unreviewed: visit or ask seniors before committing.")
    notes, used = [], set()
    for a in dict.fromkeys([*priorities, *ASPECT_ORDER]):
        best = None
        for e in reviews:
            for sent in _SENTS.split(e.text):
                sc = aspect_scores(sent)
                if sent in used or not sc.get(a) or sc[a] < max(sc.values()):
                    continue  # sentence must be mainly about aspect `a`
                best = best or (sent.strip(), e.cite_id)
        if best:
            used.add(best[0])
            tone = tag_sentiment(best[0]).value
            notes.append(AspectNote(aspect=a, summary=f'"{best[0]}"', citations=[best[1]],
                                    sentiment=tone if tone in ("pos", "neg", "mixed") else "mixed"))
    return PlaceVerdict(place_id=place.id, verdict=f"Quoted from {len(reviews)} student review(s).",
                        aspects=notes[:4])


def make_synthesize(deps: AgentDeps):
    def synthesize(state: AgentState) -> dict:
        work = state["work"]
        att = dict(state["attempts"], synth=state["attempts"]["synth"] + 1)
        prev = {v.place_id: v for v in state.get("draft", Synthesis(places=[])).places} if state.get("redo") else {}
        targets = [p for p in work.places if not state.get("redo") or p.id in state["redo"]]
        if not work.places:
            deps.tracer.log("synthesize", "skipped: no candidates", kind="decision")
            return {"draft": Synthesis(places=[]), "attempts": att, "redo": []}
        feedback = state.get("guard_feedback", "")
        for p in targets:
            evs = work.evidence.get(p.id, [])
            if not [e for e in evs if e.doc_type in ("review", "tip")]:
                continue  # nothing to summarise; guard gives the "no reviews yet" verdict
            with deps.tracer.timed("synthesize", "llm") as rec:
                user = prompts.synth_user(state["message"], state["needs"].priorities, _place_line(p),
                                          _evidence_block(evs), feedback=feedback)
                try:
                    notes = deps.llm.structured(prompts.SYNTH_SYSTEM, user, PlaceNotes, task="synthesize")
                    n_rev = len([e for e in evs if e.doc_type in ("review", "tip")])
                    v = PlaceVerdict(place_id=p.id, verdict=f"Summary of {n_rev} student review(s).",
                                     aspects=notes.aspects)
                    prev[p.id] = v
                    rec["summary"] = f"{p.name}: {len(v.aspects)} aspect notes"
                except LLMError as e:
                    prev.pop(p.id, None)
                    rec["summary"] = f"{p.name}: LLM failed ({e}); fallback"
                rec["data"] = {**rec["data"], "verdict": prev.get(p.id)}
        return {"draft": Synthesis(places=list(prev.values())), "attempts": att, "redo": []}
    return synthesize


def make_guard(deps: AgentDeps):
    def guard(state: AgentState) -> dict:
        work = state["work"].model_copy(deep=True)
        draft: Synthesis = state["draft"]
        rep = GuardReport(retried=state["attempts"]["synth"] > 1)
        allowed = {p.id for p in work.places}
        still_valid = {p.id for p in search_places(deps.conn, work.filters).places}
        kept: dict[int, PlaceVerdict] = {}
        redo: list[int] = []
        for v in draft.places:
            if v.place_id not in allowed:
                rep.hallucinated_places.append(v.place_id)
                continue
            if v.place_id not in still_valid:
                rep.constraint_violations.append(f"place {v.place_id} failed re-check")
                continue
            evs = work.evidence.get(v.place_id, [])
            valid_ids = {e.cite_id for e in evs}
            menu_ids = {e.cite_id for e in evs if e.doc_type == "menu_text"}
            notes, dropped = [], 0
            for n in v.aspects:
                # a menu can support a price/value claim, never a hygiene/taste/service one
                good = [c for c in n.citations if c in valid_ids and (c not in menu_ids or n.aspect == "value")]
                rep.invalid_citations += [c for c in n.citations if c not in valid_ids]
                if good and _NO_EVIDENCE.search(n.summary):
                    rep.dropped_notes += 1  # "no evidence for hygiene" is an absence, not a finding
                    continue
                if good:
                    notes.append(n.model_copy(update={"citations": good, "summary": clean_prose(n.summary)}))
                else:
                    dropped += 1
            rep.dropped_notes += dropped
            if dropped >= 2 or (v.aspects and not notes):
                redo.append(v.place_id)
            kept[v.place_id] = v.model_copy(update={"aspects": notes, "verdict": clean_prose(v.verdict),
                                                    "caveat": clean_prose(v.caveat)})

        if redo and state["attempts"]["synth"] < 2:
            fb = "Your previous answer cited ids that are not in this place's evidence. Cite only the ids listed."
            deps.tracer.log("guard", f"re-synthesise places {redo}: {rep.model_dump(exclude_defaults=True)}",
                            kind="decision", report=rep)
            return {"route": "retry", "guard_feedback": fb, "redo": redo, "draft": draft}

        verdicts = []
        prios = state["needs"].priorities
        for p in work.places:  # candidate order = distance order; every candidate gets a verdict
            v = kept.get(p.id)
            if v is None or (not v.aspects and work.evidence.get(p.id)):
                v = extractive_verdict(p, work.evidence.get(p.id, []), prios)
                rep.fallback_places.append(p.id)
            bad = [n.aspect for n in v.aspects if n.sentiment == "neg" and n.aspect in prios]
            if bad and not v.caveat:
                v = v.model_copy(update={"caveat": f"Reviews raise {', '.join(bad)} concerns (one of your priorities)."})
            verdicts.append(v)
        work.verdicts, work.guard = verdicts, rep
        if not work.places:
            work.notes.append("No place satisfies all hard constraints.")
        deps.tracer.log("guard", f"kept {len(verdicts)} places; report={rep.model_dump(exclude_defaults=True)}",
                        kind="decision", report=rep)
        return {"route": "next", "results": [*state["results"], work], "cursor": state["cursor"] + 1,
                "guard_feedback": "", "redo": []}
    return guard
