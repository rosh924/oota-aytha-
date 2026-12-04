"""Deterministic metrics over recorded agent answers (no LLM). Pure functions: tested offline.

Input: one record per query as written by ``eval.run_eval`` (answer JSON + trace events).
"""

from __future__ import annotations

import re
import statistics
from typing import Any

from eval.checks import EvalQuery, PlaceFacts, meal_time_ok, nearest_valid, relevant, relevant_pool, violations

_SHOWING = re.compile(r"showing (\d+)")


def _scope(kind: str, kinds: set[str]) -> str:
    if kind == "find_food":
        return "food"
    return "mess" if "find_food" in kinds else "mess_only"


def tool_set(plan: dict | None) -> set[str]:
    if not plan:
        return set()
    return {s["kind"] for s in plan.get("subtasks", [])} | set(plan.get("actions", []))


def jaccard(a: set, b: set) -> float:
    return 1.0 if not a and not b else len(a & b) / len(a | b)


def _events(rec: dict, node: str) -> list[dict]:
    return [e for e in rec["trace"] if e["node"] == node]


def _diet_eq(label: str | None, got: str | None) -> bool:
    return (label or "any") == (got or "any")


def parse_accuracy(q: EvalQuery, needs: dict) -> dict[str, bool]:
    lab = q.labels
    out = {"diet": _diet_eq(lab.diet, needs.get("diet")),
           "budget_per_meal": lab.budget_per_meal == needs.get("budget_per_meal"),
           "open_at": lab.open_at == needs.get("open_at"),
           "monthly_plan": lab.wants_monthly_plan == bool(needs.get("wants_monthly_plan")),
           "max_monthly_price": lab.max_monthly_price == needs.get("max_monthly_price")}
    return out


def self_correction(rec: dict) -> list[dict]:
    """Each relax / reformulate event and whether the *next* measurement improved:
    relax -> more candidates shown; reformulate -> fewer (place, topic) evidence gaps."""
    out, ev = [], rec["trace"]
    for i, e in enumerate(ev):
        if e["node"] == "relax_soft" and "->" in e["summary"]:
            before = next((x for x in reversed(ev[:i]) if x["node"] == "search_places"), None)
            after = next((x for x in ev[i + 1:] if x["node"] == "search_places"), None)
            b = int(_SHOWING.search(before["summary"]).group(1)) if before else 0
            a = int(_SHOWING.search(after["summary"]).group(1)) if after else b
            out.append({"kind": "relax", "before": b, "after": a, "improved": a > b})
        elif e["node"] == "reformulate":
            before = next((x for x in reversed(ev[:i]) if x["node"] == "grade"), None)
            after = next((x for x in ev[i + 1:] if x["node"] == "grade"), None)
            miss = lambda g: sum(len(v) for v in (g or {}).get("data", {}).get("gaps", {}).values())  # noqa: E731
            b, a = miss(before), miss(after) if after else miss(before)
            out.append({"kind": "reformulate", "before": b, "after": a, "improved": a < b})
    return out


def citation_stats(rec: dict) -> dict[str, Any]:
    ans = rec["answer"]
    notes = valid = 0
    for r in ans["results"]:
        ev = {pid: {e["cite_id"] for e in evs} for pid, evs in r["evidence"].items()}
        for v in r["verdicts"]:
            ok_ids = ev.get(str(v["place_id"]), ev.get(v["place_id"], set()))
            for n in v["aspects"]:
                notes += 1
                valid += bool(n["citations"]) and all(c in ok_ids for c in n["citations"])
    produced = sum(len((e["data"].get("verdict") or {}).get("aspects", [])) for e in _events(rec, "synthesize"))
    dropped = sum((e["data"].get("report") or {}).get("dropped_notes", 0) for e in _events(rec, "guard"))
    bad_ids = sum(len((e["data"].get("report") or {}).get("invalid_citations", [])) for e in _events(rec, "guard"))
    fallback = sum(len(r["guard"].get("fallback_places", [])) for r in ans["results"])
    retried = sum(1 for e in _events(rec, "guard") if "re-synthesise" in e["summary"])
    return {"notes": notes, "valid_notes": valid, "llm_notes_produced": produced, "llm_notes_dropped": dropped,
            "invalid_citation_ids": bad_ids, "fallback_places": fallback, "guard_retries": retried}


def score_query(q: EvalQuery, rec: dict, facts: dict[int, PlaceFacts]) -> dict[str, Any]:
    if rec.get("error"):
        return {"id": q.id, "category": q.category, "error": rec["error"]}
    ans = rec["answer"]
    kinds = {r["subtask"]["kind"] for r in ans["results"]}
    viol, meal_bad, p3, rec3, base3, shown, pools = [], [], [], [], [], 0, 0
    for r in ans["results"]:
        scope = _scope(r["subtask"]["kind"], kinds)
        places = [facts[p["id"]] for p in r["places"]]
        shown += len(places)
        for f in places:
            v = violations(f, q.labels, scope)
            if v:
                viol.append({"place": f.name, "subtask": r["subtask"]["kind"], "violations": v})
            if scope == "food" and not meal_time_ok(f, q.labels.meal):
                meal_bad.append(f.name)
        pool = relevant_pool(facts, q.labels, scope, q.priorities)
        pools += len(pool)
        if places and not q.expect_empty:
            top = places[:3]
            p3.append(sum(relevant(f, q.labels, scope, q.priorities) for f in top) / len(top))
            if pool:
                rec3.append(sum(relevant(f, q.labels, scope, q.priorities) for f in top) / min(3, len(pool)))
            base = nearest_valid(facts, q.labels, scope)
            if base:
                base3.append(sum(relevant(f, q.labels, scope, q.priorities) for f in base) / len(base))
    expected = set(q.tools)
    raw, final = tool_set(rec.get("plan_raw")), tool_set(ans["plan"])
    md = ans["markdown"]
    empty = shown == 0
    out: dict[str, Any] = {
        "id": q.id, "category": q.category, "places_shown": shown, "violations": viol,
        "meal_time_mismatches": meal_bad,
        "p_at_3": statistics.mean(p3) if p3 else None,
        "recall_at_3": statistics.mean(rec3) if rec3 else None,
        "baseline_p_at_3": statistics.mean(base3) if base3 else None,
        "relevant_pool": pools,
        "tools_expected": sorted(expected), "tools_raw": sorted(raw), "tools_final": sorted(final),
        "tools_exact_raw": raw == expected, "tools_exact_final": final == expected,
        "tools_jaccard_raw": jaccard(raw, expected), "tools_jaccard_final": jaccard(final, expected),
        "plan_repairs": len(ans.get("plan_repairs", [])),
        "parse": parse_accuracy(q, ans["needs"]),
        "empty": empty,
        "refusal_ok": (empty and "Nothing fits" in md) if q.expect_empty else None,
        "false_empty": (not q.expect_empty) and empty and pools > 0,
        "self_correction": self_correction(rec),
        "citations": citation_stats(rec),
        "latency_s": rec["latency_ms"] / 1000,
    }
    if q.expect_profile:
        ep, needs = q.expect_profile, ans["needs"]
        ok = _diet_eq(ep.get("diet"), needs.get("diet"))
        if "priorities" in ep:
            ok = ok and set(ep["priorities"]) <= set(needs.get("priorities", []))
        if "profile_unchanged" in ep:
            ok = ok and rec.get("profile_after", {}).get("diet") == ep["profile_unchanged"]
        out["memory_ok"] = ok
    return out


def _mean(xs: list[float]) -> float | None:
    xs = [x for x in xs if x is not None]
    return round(statistics.mean(xs), 3) if xs else None


def _pct(xs: list[bool]) -> float | None:
    return round(100 * sum(xs) / len(xs), 1) if xs else None


def aggregate(rows: list[dict]) -> dict[str, Any]:
    ok = [r for r in rows if "error" not in r]
    places = sum(r["places_shown"] for r in ok)
    bad_places = sum(len(r["violations"]) for r in ok)
    lat = sorted(r["latency_s"] for r in ok)
    cit = [r["citations"] for r in ok]
    produced = sum(c["llm_notes_produced"] for c in cit)
    sc = [s for r in ok for s in r["self_correction"]]
    parse_fields = {k: _pct([r["parse"][k] for r in ok]) for k in (ok[0]["parse"] if ok else {})}
    cats: dict[str, dict] = {}
    for c in dict.fromkeys(r["category"] for r in ok):
        rs = [r for r in ok if r["category"] == c]
        cats[c] = {"n": len(rs), "violating_places": sum(len(r["violations"]) for r in rs),
                   "p_at_3": _mean([r["p_at_3"] for r in rs]), "baseline_p_at_3": _mean([r["baseline_p_at_3"] for r in rs]),
                   "tools_exact_final": _pct([r["tools_exact_final"] for r in rs]),
                   "latency_s": _mean([r["latency_s"] for r in rs])}
    return {
        "queries": len(rows), "errors": len(rows) - len(ok),
        "places_shown": places, "violating_places": bad_places,
        "violation_rate_pct": round(100 * bad_places / places, 2) if places else 0.0,
        "queries_with_violation": sum(bool(r["violations"]) for r in ok),
        "meal_time_mismatches": sum(len(r["meal_time_mismatches"]) for r in ok),
        "p_at_3": _mean([r["p_at_3"] for r in ok]), "recall_at_3": _mean([r["recall_at_3"] for r in ok]),
        "baseline_p_at_3": _mean([r["baseline_p_at_3"] for r in ok if r["p_at_3"] is not None]),
        "tools_exact_raw_pct": _pct([r["tools_exact_raw"] for r in ok]),
        "tools_exact_final_pct": _pct([r["tools_exact_final"] for r in ok]),
        "tools_jaccard_raw": _mean([r["tools_jaccard_raw"] for r in ok]),
        "tools_jaccard_final": _mean([r["tools_jaccard_final"] for r in ok]),
        "parse_accuracy_pct": parse_fields,
        "refusal_accuracy_pct": _pct([r["refusal_ok"] for r in ok if r["refusal_ok"] is not None]),
        "false_empty": sum(r["false_empty"] for r in ok),
        "memory_accuracy_pct": _pct([r["memory_ok"] for r in ok if "memory_ok" in r]),
        "citation_validity_pct": _pct([True] * sum(c["valid_notes"] for c in cit)
                                      + [False] * sum(c["notes"] - c["valid_notes"] for c in cit)),
        "llm_notes_produced": produced,
        "llm_notes_dropped_by_guard": sum(c["llm_notes_dropped"] for c in cit),
        "llm_raw_note_validity_pct": round(100 * (1 - sum(c["llm_notes_dropped"] for c in cit) / produced), 1) if produced else None,
        "fallback_places": sum(c["fallback_places"] for c in cit),
        "guard_retries": sum(c["guard_retries"] for c in cit),
        "self_correction_triggered": len(sc),
        "self_correction_improved": sum(s["improved"] for s in sc),
        "latency_p50_s": round(statistics.median(lat), 1) if lat else None,
        "latency_p95_s": round(lat[min(len(lat) - 1, int(0.95 * len(lat)))], 1) if lat else None,
        "latency_max_s": round(lat[-1], 1) if lat else None,
        "by_category": cats,
    }
