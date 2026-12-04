"""Render an AgentAnswer as Markdown. Facts come from the DB; only opinions come from the LLM."""

from __future__ import annotations

from app.agent.state import AgentAnswer, SubtaskResult

_TITLE = {"find_food": "Places to eat", "find_mess_plan": "Monthly mess / tiffin plans"}
_SENT = {"pos": "👍", "neg": "👎", "mixed": "➖"}


def _needs_line(a: AgentAnswer) -> str:
    n = a.needs
    bits = []
    if n.diet and n.diet != "any":
        bits.append(n.diet.replace("_", " "))
    if n.budget_per_meal:
        bits.append(f"≤ ₹{n.budget_per_meal:.0f}/meal")
    if n.open_at:
        bits.append(f"open at {n.open_at}")
    if n.meal:
        bits.append(n.meal)
    if n.dishes:
        bits.append("craving: " + ", ".join(n.dishes))
    if n.wants_monthly_plan:
        bits.append("monthly plan" + (f" ≤ ₹{n.max_monthly_price:,.0f}" if n.max_monthly_price else ""))
    if n.priorities:
        bits.append("priorities: " + ", ".join(n.priorities))
    line = "**Understood:** " + (" · ".join(bits) or "no specific constraints")
    if a.profile_applied:
        line += f"  \n_Using your saved preferences: {'; '.join(a.profile_applied)}_"
    return line


def _subtask(i: int, r: SubtaskResult, priorities: list[str]) -> list[str]:
    out = [f"### {i}. {_TITLE[r.subtask.kind]}" + (f" ({r.subtask.meal})" if r.subtask.meal else "")]
    out += [f"> {x.note}" for x in r.relaxations]
    out += [f"> {n}" for n in r.notes if n.startswith("No place here mentions")]
    if not r.places:
        out.append("Nothing fits all of your hard constraints, and I won't suggest something that breaks them.")
        if r.hard_near_misses:
            out.append("Closest options, each failing exactly one requirement:")
            out += [f"- {n.place.name}: fails **{n.failed}**" for n in r.hard_near_misses]
        elif r.excluded:  # nothing misses by just one requirement: show which ones bind hardest
            counts = ", ".join(f"{k} {v}" for k, v in sorted(r.excluded.items(), key=lambda kv: -kv[1]))
            out.append(f"No place misses by only one requirement. Of {r.considered} places checked, "
                       f"how many fail each one: {counts}. Loosening the biggest blocker helps most.")
        return out
    for p, v in zip(r.places, r.verdicts):
        hours = ", ".join(p.hours)
        plans = "; ".join(f"{x.name} ₹{x.monthly_price:,.0f}/mo" for x in p.plans)
        price = f"from ₹{p.effective_price:.0f}" if p.effective_price else "price unknown"
        dish = f" · 🍽️ {', '.join(p.matched_dishes)}" if p.matched_dishes else ""
        out.append(" · ".join(x for x in (f"**{p.name}**", p.type, p.area, f"{p.distance_km} km", price, hours) if x)
                   + dish
                   + (f" · plans: {plans}" if plans and r.subtask.kind == "find_mess_plan" else ""))
        out.append(v.verdict)
        for n in v.aspects:
            cites = "".join(f"[{c}]" for c in n.citations)
            out.append(f"- {_SENT[n.sentiment]} **{n.aspect.title()}:** {n.summary} {cites}")
        if v.caveat:
            out.append(f"- ⚠️ {v.caveat}")
        out.append("")
    line = r.comparison or comparison_line(r, priorities)
    if line:
        out.append(f"**In short:** {line}")
    return out


def comparison_line(r: SubtaskResult, priorities: list[str]) -> str:
    """Deterministic comparison built only from guard-checked, cited notes."""
    if len(r.places) < 2:
        return ""
    parts = [f"nearest is {r.places[0].name} ({r.places[0].distance_km} km)"]
    priced = [p for p in r.places if p.effective_price is not None]
    if priced:  # real (OSM) places often have no price yet: say nothing rather than guess
        cheapest = min(priced, key=lambda p: p.effective_price)
        parts.append(f"cheapest is {cheapest.name} (from ₹{cheapest.effective_price:.0f})")
    for a in priorities[:2]:
        score = {v.place_id: sum({"pos": 1, "neg": -1}.get(n.sentiment, 0) for n in v.aspects if n.aspect == a)
                 for v in r.verdicts}
        best = max(score, key=score.get) if score else None
        if best is not None and score[best] > 0:
            name = next(p.name for p in r.places if p.id == best)
            parts.append(f"best-reviewed on {a} is {name}")
        worst = [next(p.name for p in r.places if p.id == pid) for pid, sc in score.items() if sc < 0]
        if worst:
            parts.append(f"{a} complaints for {', '.join(worst)}")
    return "; ".join(parts) + "."


def render_markdown(a: AgentAnswer) -> str:
    lines = [_needs_line(a), ""]
    if any(p.synthetic for r in a.results for p in r.places):
        lines += ["_Demo data: these places are synthetic._", ""]
    for i, r in enumerate(a.results, 1):
        lines += _subtask(i, r, a.needs.priorities) + [""]
    for act in a.actions:
        lines += [f"### {act.title}", act.content if act.action != "draft_message" else f"> {act.content}"]
        if act.action == "draft_message" and act.data.get("warning"):
            lines.append(f"_{act.data['warning']}_")
        lines.append("")
    if a.sources:
        lines.append("**Sources**")
        for e in a.sources:
            t = e.text if len(e.text) < 140 else e.text[:137] + "..."
            lines.append(f"- [{e.cite_id}] {e.place_name} ({e.doc_type}): \"{t}\"")
    return "\n".join(lines).strip() + "\n"
