"""parse_needs -> load_profile -> plan."""

from __future__ import annotations

import re

from app.agent import prompts
from app.agent.deps import AgentDeps
from app.agent.llm import LLMError
from app.agent.rules import extract_all, extract_diet
from app.agent.state import AgentState, NeedsSpec, Plan, SubTask
from app.core.timeutils import parse_time
from app.memory.profile import get_profile

HARD_FIELDS = ("diet", "budget_per_meal", "max_monthly_price", "open_at", "meal")
_PERMANENT_DIET = re.compile(r"\bi(?:'m| am)\s+(?:a\s+)?(?:jain|vegetarian|veg|eggetarian|pure veg)", re.I)


def grounded(field: str, value, message: str) -> bool:
    """Is there textual evidence in ``message`` for an LLM-extracted hard constraint?"""
    t = message.lower().replace(",", "")
    if field == "diet":
        return extract_diet(message) is not None  # diet words only; never inferred from vibes
    if field in ("budget_per_meal", "max_monthly_price"):
        nums = {float(n) for n in re.findall(r"\d+(?:\.\d+)?", t)}
        nums |= {float(n) * 1000 for n in re.findall(r"(\d+(?:\.\d+)?)\s*k\b", t)}
        return float(value) in nums
    if field == "meal":
        return re.search(r"breakfast|lunch|dinner|supper|snack", t) is not None
    if field == "open_at":
        return re.search(r"\d\s*(?:am|pm|a\.m|p\.m|:\d\d)|o'?clock|midnight|noon|late|night|after \d|till \d|until \d", t) is not None
    return True


def merge_with_rules(llm: NeedsSpec, rules: dict, message: str | None = None
                     ) -> tuple[NeedsSpec, dict[str, str], list[str]]:
    """Rule hits override the LLM on hard-constraint fields; an LLM-only value is kept only if
    the message contains evidence for it (``message`` given). Returns (needs, sources, disagreements).

    Live-run bug this prevents: for "Suggest a mess under 4000 a month" the LLM invented
    diet=veg, which silently blocked the user's saved Jain diet from being applied.
    """
    data = llm.model_dump()
    sources: dict[str, str] = {}
    disagreements: list[str] = []
    for f in HARD_FIELDS:
        rv, lv = rules.get(f), data.get(f)
        if rv is not None:
            if lv is not None and lv != rv:
                disagreements.append(f"{f}: llm={lv!r} rule={rv!r} -> rule")
            data[f], sources[f] = rv, "rule"
        elif lv is not None:
            if message is not None and not grounded(f, lv, message):
                disagreements.append(f"{f}: llm={lv!r} not grounded in the message -> dropped")
                data[f] = None
            else:
                sources[f] = "llm"
    if data["open_at"] is not None:  # LLM may emit '9:30 PM' or junk despite the schema hint
        try:
            data["open_at"] = parse_time(data["open_at"]).strftime("%H:%M")
        except ValueError:
            disagreements.append(f"open_at: unparseable {data['open_at']!r} dropped")
            data["open_at"] = None
            sources.pop("open_at", None)
    # Plausibility: a 7B model sometimes copies the per-meal budget into the monthly field
    # (or vice versa). A monthly plan under Rs 1000 or a meal over Rs 1000 is not credible.
    mp, bpm = data.get("max_monthly_price"), data.get("budget_per_meal")
    if mp is not None and mp < 1000:
        disagreements.append(f"max_monthly_price={mp} implausible (< 1000) -> dropped")
        data["max_monthly_price"] = None
        sources.pop("max_monthly_price", None)
    if bpm is not None and bpm >= 1000:
        disagreements.append(f"budget_per_meal={bpm} implausible (>= 1000) -> treated as monthly")
        data["budget_per_meal"] = None
        sources.pop("budget_per_meal", None)
        if data.get("max_monthly_price") is None:
            data["max_monthly_price"], sources["max_monthly_price"] = bpm, "rule"
    data["wants_monthly_plan"] = bool(data["wants_monthly_plan"] or rules.get("wants_monthly_plan"))
    data["priorities"] = list(dict.fromkeys([*data["priorities"], *rules.get("priorities", [])]))
    data["dishes"] = list(rules.get("dishes", []))  # soft ranking preference, rules only
    return NeedsSpec.model_validate(data), sources, disagreements


def make_parse(deps: AgentDeps):
    def parse_needs(state: AgentState) -> dict:
        msg = state["message"]
        with deps.tracer.timed("parse_needs", "llm") as rec:
            try:
                llm_needs = deps.llm.structured(prompts.PARSE_SYSTEM, msg, NeedsSpec, task="parse")
                err = None
            except LLMError as e:
                llm_needs, err = NeedsSpec(), str(e)
            rules = extract_all(msg)
            needs, sources, disagreements = merge_with_rules(llm_needs, rules, msg)
            if _PERMANENT_DIET.search(msg):
                needs.diet_is_permanent = True
            rec["summary"] = ("LLM parse failed, using rules only. " if err else "") + (
                f"diet={needs.diet} budget={needs.budget_per_meal} open_at={needs.open_at} "
                f"plan={needs.wants_monthly_plan} priorities={needs.priorities}")
            rec["data"] = {"llm": llm_needs, "rules": rules, "disagreements": disagreements, "error": err}
        return {"needs": needs, "needs_sources": sources}
    return parse_needs


def make_load_profile(deps: AgentDeps):
    def load_profile(state: AgentState) -> dict:
        needs = state["needs"].model_copy(deep=True)
        sources = dict(state.get("needs_sources", {}))
        prof = get_profile(deps.conn, state["user_id"])
        applied: list[str] = []
        if needs.diet is None and prof.diet:
            needs.diet, sources["diet"] = prof.diet, "profile"
            applied.append(f"diet: {prof.diet}")
        if not needs.priorities and prof.priorities:
            needs.priorities = list(prof.priorities)
            sources["priorities"] = "profile"
            applied.append(f"priorities: {', '.join(prof.priorities)}")
        deps.tracer.log("load_profile", f"saved prefs applied: {applied or 'none'}", profile=prof)
        return {"needs": needs, "needs_sources": sources, "profile_applied": applied}
    return load_profile


def default_plan(needs: NeedsSpec) -> Plan:
    q = " ".join([*needs.priorities, "jain" if needs.diet == "jain" else "", "good food"]).strip()
    subs = [SubTask(kind="find_food", meal=needs.meal, place_types=needs.place_types, retrieval_query=q)]
    if needs.wants_monthly_plan:
        subs.append(SubTask(kind="find_mess_plan", place_types=["mess", "tiffin"],
                            retrieval_query=f"{q} monthly mess plan", apply_hours=False))
    return Plan(subtasks=subs, actions=["cost_compare"] if needs.wants_monthly_plan else [])


#: An action tool stays in the plan only if the message asks for it. Phase 5 eval: every tool
#: mismatch left after repair was an *extra* tool (a checklist or WhatsApp draft nobody asked for).
_ACTION_TRIGGERS = {
    "draft_message": r"whats ?app|message|draft|text (?:them|the owner)|contact|write to",
    "visit_checklist": r"check ?list|what (?:to|should i) (?:check|look|ask)|when i visit",
    "cost_compare": r"compar|cheaper|worth|vs\.?|versus|or eat (?:out|outside)|save money",
}


def repair_plan(plan: Plan, needs: NeedsSpec, message: str) -> tuple[Plan, list[str]]:
    """Deterministic fixes so a weak plan can never weaken a hard constraint or miss a sub-task."""
    p = plan.model_copy(deep=True)
    fixes: list[str] = []
    kinds = {s.kind for s in p.subtasks}
    if needs.wants_monthly_plan and "find_mess_plan" not in kinds:
        p.subtasks.append(SubTask(kind="find_mess_plan", place_types=["mess", "tiffin"],
                                  retrieval_query=" ".join(needs.priorities + ["monthly mess plan"]),
                                  apply_hours=False))
        fixes.append("added missing find_mess_plan sub-task")
    meal_words = re.search(r"breakfast|lunch|dinner|snack|eat|food|place|restaurant|cafe|canteen", message, re.I)
    if "find_food" not in {s.kind for s in p.subtasks} and (not needs.wants_monthly_plan or meal_words):
        p.subtasks.insert(0, SubTask(kind="find_food", meal=needs.meal, place_types=needs.place_types,
                                     retrieval_query=" ".join(needs.priorities + ["good food"])))
        fixes.append("added missing find_food sub-task")
    has_food = any(s.kind == "find_food" for s in p.subtasks)
    for s in p.subtasks:
        # A constraint may be scoped away only from a mess sub-task when another sub-task owns it.
        if not (s.kind == "find_mess_plan" and has_food):
            if not s.apply_hours or not s.apply_budget:
                fixes.append(f"{s.kind}: re-applied hours/budget (cannot drop hard constraints)")
            s.apply_hours = s.apply_budget = True
        if s.kind == "find_mess_plan" and not s.place_types:
            s.place_types = ["mess", "tiffin"]
            fixes.append("find_mess_plan: defaulted place_types to mess, tiffin")
        if not s.retrieval_query.strip():
            s.retrieval_query = " ".join(needs.priorities) or "good food"
            fixes.append(f"{s.kind}: empty retrieval_query filled")
    p.subtasks = p.subtasks[:3]
    wanted = list(dict.fromkeys([*p.actions, *needs.requested_actions]))
    if "schedule_visit" in wanted and not re.search(
            r"schedul|calendar|remind|book a visit|visit (?:on|at|this|next|tomorrow)", message, re.I):
        wanted.remove("schedule_visit")
        fixes.append("removed schedule_visit (user did not ask to schedule)")
    for tool, why in _ACTION_TRIGGERS.items():
        if tool in wanted and not re.search(why, message, re.I) and not (
                tool == "cost_compare" and needs.wants_monthly_plan):
            wanted.remove(tool)
            fixes.append(f"removed {tool} (not asked for)")
    if needs.wants_monthly_plan and "cost_compare" not in wanted:
        wanted.append("cost_compare")
        fixes.append("added cost_compare (monthly plan considered)")
    p.actions = wanted
    return p, fixes


def make_plan(deps: AgentDeps):
    tools_doc = "\n".join(f"- {k}: {v}" for k, v in {
        "search_places": "SQL hard filters (diet, budget, hours, distance, plan) -> candidate places",
        "retrieve_evidence": "hybrid BM25+vector search over reviews/tips/menus for candidates",
        "cost_compare": "monthly plan vs eating out calculator",
        "draft_message": "WhatsApp message draft to the owner (never sent)",
        "visit_checklist": "what to check when visiting",
        "schedule_visit": "calendar event (.ics) for a visit",
    }.items())

    def plan(state: AgentState) -> dict:
        needs = state["needs"]
        with deps.tracer.timed("plan", "llm") as rec:
            try:
                raw = deps.llm.structured(prompts.PLAN_SYSTEM.format(tools=tools_doc),
                                          prompts.plan_user(state["message"], needs.model_dump_json()),
                                          Plan, task="plan")
                err = None
            except LLMError as e:
                raw, err = default_plan(needs), str(e)
            final, fixes = repair_plan(raw, needs, state["message"])
            rec["summary"] = (f"{len(final.subtasks)} sub-task(s): "
                              + ", ".join(s.kind for s in final.subtasks)
                              + f"; actions={final.actions}" + (f"; repairs={len(fixes)}" if fixes else ""))
            rec["data"] = {"raw_plan": raw, "repairs": fixes, "error": err}
        return {"plan": final, "plan_raw": raw, "plan_repairs": fixes + ([f"LLM plan failed: {err}"] if err else []),
                "cursor": 0, "results": [], "actions": []}
    return plan
