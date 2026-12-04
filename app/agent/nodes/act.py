"""actions (deterministic tools) -> update_profile -> respond."""

from __future__ import annotations

import re

from statistics import median

from app.agent.deps import AgentDeps
from app.agent.render import comparison_line, render_markdown
from app.agent.state import ActionResult, AgentAnswer, AgentState, SubtaskResult
from app.core.enums import COMPATIBLE_ITEM_DIETS, DietReq
from app.core.schemas import PlaceSummary
from app.memory.profile import get_profile, save_profile
from app.tools.cost_compare import cost_compare
from app.tools.outreach import draft_message, schedule_visit, visit_checklist


def message_intent(message: str, place_type: str, diet: str | None) -> str:
    """What the WhatsApp draft should ask. What the user explicitly asked for wins; otherwise the
    default follows the place type. (Live-run bug: "draft a message asking about a trial meal"
    produced an opening-hours question because only the place type was used.)"""
    t = message.lower()
    if re.search(r"\btrial\b|try (?:a|one|the) meal|taste first", t):
        return "ask_trial_meal"
    if re.search(r"plan details|monthly plan|menu|subscription", t) and place_type in ("mess", "tiffin"):
        return "ask_plan_details"
    if re.search(r"open (?:today|now|till|until)|timings?|hours", t):
        return "ask_availability"
    if place_type in ("mess", "tiffin"):
        return "ask_plan_details"
    return "ask_jain_options" if diet == "jain" else "ask_availability"


def _top(results: list[SubtaskResult], kind: str | None = None) -> PlaceSummary | None:
    for r in results:
        if (kind is None or r.subtask.kind == kind) and r.places:
            return r.places[0]
    return None


def _cost(state: AgentState) -> ActionResult | None:
    needs, results = state["needs"], state["results"]
    mess = _top(results, "find_mess_plan")
    if mess is None or not mess.plans:
        return None
    ok_diets = COMPATIBLE_ITEM_DIETS[DietReq(needs.diet or "any")]
    plans = [x for x in mess.plans if x.diet in ok_diets
             and (needs.max_monthly_price is None or x.monthly_price <= needs.max_monthly_price)]
    if not plans:  # never compare against a plan the user can't eat or can't afford
        return None
    plan = min(plans, key=lambda x: (abs(x.meals_per_day - 2), x.monthly_price))
    food_prices = [p.effective_price for r in results if r.subtask.kind == "find_food"
                   for p in r.places if p.effective_price]
    if food_prices:
        out_price, basis = float(median(food_prices)), "median cheapest-meal price of the eating-out options above"
    elif needs.budget_per_meal:
        out_price, basis = needs.budget_per_meal, "your per-meal budget"
    else:
        return None
    c = cost_compare(plan.monthly_price, plan.meals_per_day, out_price)
    content = (f"{mess.name} '{plan.name}': Rs {plan.monthly_price:,.0f}/month for {plan.meals_per_day} meals/day "
               f"(~Rs {c.plan_cost_per_meal:.0f}/meal over {c.days_per_month} days) vs eating out at "
               f"Rs {out_price:.0f}/meal ({basis}) = Rs {c.eating_out_total:,.0f}/month. {c.verdict}")
    return ActionResult(action="cost_compare", place_id=mess.id, title="Monthly mess vs eating out",
                        content=content, data=c.model_dump())


def make_actions(deps: AgentDeps):
    def actions(state: AgentState) -> dict:
        needs, results, out = state["needs"], state["results"], []
        target = _top(results, "find_mess_plan") or _top(results)
        for a in state["plan"].actions:
            with deps.tracer.timed(a) as rec:
                res: ActionResult | None = None
                if a == "cost_compare":
                    res = _cost(state)
                elif target is not None and a == "draft_message":
                    intent = message_intent(state["message"], target.type, needs.diet)
                    d = draft_message(target, intent, needs.diet)
                    res = ActionResult(action=a, place_id=target.id, title=f"WhatsApp draft to {target.name}",
                                       content=d.text, data=d.model_dump())
                elif target is not None and a == "visit_checklist":
                    c = visit_checklist(target, needs.priorities, needs.diet)
                    res = ActionResult(action=a, place_id=target.id, title=f"Visit checklist: {target.name}",
                                       content="\n".join(f"- [ ] {i}" for i in c.items), data=c.model_dump())
                elif target is not None and a == "schedule_visit":
                    ev = schedule_visit(target)
                    res = ActionResult(action=a, place_id=target.id, title=f"Visit {target.name} (calendar stub)",
                                       content=f"Suggested slot {ev.start}; .ics attached (not added to any calendar).",
                                       data=ev.model_dump())
                rec["summary"] = res.title if res else "skipped (no suitable place or data)"
                rec["data"] = {"result": res}
                if res:
                    out.append(res)
        return {"actions": out}
    return actions


def make_update_profile(deps: AgentDeps):
    def update_profile(state: AgentState) -> dict:
        needs, src = state["needs"], state.get("needs_sources", {})
        prof = get_profile(deps.conn, state["user_id"])
        changed = []
        if needs.diet and src.get("diet") in ("llm", "rule") and needs.diet_is_permanent and prof.diet != needs.diet:
            prof.diet = needs.diet
            changed.append(f"diet={needs.diet}")
        if needs.priorities and src.get("priorities") != "profile" and prof.priorities != needs.priorities:
            prof.priorities = list(needs.priorities)
            changed.append(f"priorities={needs.priorities}")
        prof.recent_queries.append(state["message"])
        save_profile(deps.conn, prof)
        deps.tracer.log("update_profile", f"saved: {changed or 'nothing new'}")
        return {}
    return update_profile


def make_respond(deps: AgentDeps):
    def respond(state: AgentState) -> dict:
        used = {c for r in state["results"] for v in r.verdicts for n in v.aspects for c in n.citations}
        sources = [e for r in state["results"] for evs in r.evidence.values() for e in evs if e.cite_id in used]
        sources = list({e.cite_id: e for e in sources}.values())
        ans = AgentAnswer(
            message=state["message"], needs=state["needs"], needs_sources=state.get("needs_sources", {}),
            profile_applied=state.get("profile_applied", []), plan=state["plan"],
            plan_repairs=state.get("plan_repairs", []), results=state["results"],
            actions=state.get("actions", []), sources=sources,
            trace_path=str(deps.tracer.path) if deps.tracer.path else None,
        )
        for r in ans.results:
            r.comparison = comparison_line(r, ans.needs.priorities)
        ans.markdown = render_markdown(ans)
        deps.tracer.log("respond", f"{sum(len(r.places) for r in ans.results)} places, "
                        f"{len(sources)} cited sources, {len(ans.actions)} actions")
        return {"answer": ans}
    return respond
