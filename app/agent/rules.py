"""Deterministic extraction of hard constraints, used to cross-check the LLM parser.

Small models occasionally drop or garble exactly the fields that matter most (a missed
"under Rs 100" or "9:30 PM" read as 09:30). Because a wrong hard constraint means a wrong
recommendation, regex rules extract diet / budget / time / monthly-plan signals, and on
those fields a rule hit overrides the LLM (the disagreement is traced). The LLM still
handles everything fuzzy: priorities phrasing, soft preferences, place types, actions.
"""

from __future__ import annotations

import re

from app.core.dishes import extract_dishes
from app.core.timeutils import parse_time

_MONEY = r"(?:rs\.?|₹|inr|rupees)?\s*"
_BUDGET = re.compile(
    rf"(?:under|below|less than|within|max(?:imum)?|up ?to|upto|<=?|budget(?: of| is)?)\s*{_MONEY}(\d[\d,]*)"
    r"(?:\s*(?:rs|rupees|₹))?(?P<monthly>\s*(?:/|per|a|each)?\s*(?:month|monthly|pm\b))?",
    re.I,
)
_TIME = re.compile(
    r"(?:open|opened|available)?\s*(?P<prep>after|till|until|past|at|around|by|beyond)\s+"
    r"(?P<time>\d{1,2}(?:[:.]\d{2})?\s*(?:[ap]\.?\s?m\.?)?(?![\d%])|midnight|noon)",
    re.I,
)
_NIGHT = re.compile(r"\b(night|tonight|dinner|late|evening|pm)\b", re.I)


def extract_diet(text: str) -> str | None:
    t = text.lower()
    if re.search(r"\bjain\b|no onion|without onion|no garlic|satvik|sattvic", t):
        return "jain"
    if re.search(r"pure[\s-]?veg|only veg kitchen|strictly veg", t):
        return "pure_veg"
    if re.search(r"egg(?:etarian|itarian)|veg (?:and|\+|or) eggs?|eggs?[\s-]?(?:friendly|ok|okay|is fine|are fine)",
                 t) and not re.search(r"\bno eggs?\b|(?:don'?t|do not|never) eat eggs?", t):
        return "egg"
    if re.search(r"non[\s-]?veg|chicken|mutton|fish|meat|biryani", t):
        return "any"
    if re.search(r"\b(?:veg|vegetarian|veggie)\b|(?:don'?t|do not|never) eat (?:meat|non[\s-]?veg)|\bno meat\b", t):
        return "veg"
    return None


def extract_budget(text: str) -> tuple[float | None, float | None]:
    """Return ``(per_meal, monthly)``. Amounts >= 1000 or marked per month count as monthly."""
    per_meal = monthly = None
    for m in _BUDGET.finditer(text):
        amount = float(m.group(1).replace(",", ""))
        if m.group("monthly") or amount >= 1000:
            monthly = monthly or amount
        else:
            per_meal = per_meal or amount
    return per_meal, monthly


def extract_open_at(text: str) -> str | None:
    """'open after 9:30 PM' -> '21:30'; 'open till 1 am' -> '00:59' (closing times are
    exclusive, so "till X" means open one minute before X). A bare hour (no am/pm) is read
    as PM only when the message talks about night/dinner; otherwise it is left to the LLM."""
    for m in _TIME.finditer(text):
        raw = m.group("time").strip()
        try:
            t = parse_time(raw)
        except ValueError:
            continue
        if raw.lower() not in ("midnight", "noon") and not re.search(r"[ap]\.?\s?m", raw, re.I):
            if 1 <= t.hour <= 11 and _NIGHT.search(text):
                t = t.replace(hour=t.hour + 12)
            elif t.hour < 12:
                continue
        minutes = t.hour * 60 + t.minute
        if m.group("prep").lower() in ("till", "until", "by"):
            minutes = (minutes - 1) % (24 * 60)
        return f"{minutes // 60:02d}:{minutes % 60:02d}"
    return None


_MEAL = (("breakfast", r"breakfast|tiffin in the morning|morning tiffin"), ("lunch", r"lunch"),
         ("dinner", r"dinner|supper"), ("snacks", r"snacks?"))


def extract_meal(text: str) -> str | None:
    """'veg lunch under 80' -> 'lunch'. Only explicit meal words; the first one mentioned wins.
    Found by the Phase 5 eval: the LLM parser left ``meal`` empty on all 30 queries (17 name a meal),
    so "dinner" places that close at 6 pm were recommended."""
    hits = [(m.start(), meal) for meal, pat in _MEAL if (m := re.search(rf"\b(?:{pat})\b", text, re.I))]
    return min(hits)[1] if hits else None


def wants_monthly_plan(text: str) -> bool:
    return re.search(r"\bmess\b|monthly|meal plan|tiffin (?:plan|service)|subscription", text, re.I) is not None


_PRIORITY = {
    "hygiene": r"hygien|clean|dirty|cockroach|food poisoning",
    "taste": r"\btaste|tasty|flavou?r|home[\s-]?style|homely",
    "portion": r"portion|quantity|filling|refill",
    "value": r"value for money|worth",
    "service": r"service|staff|friendly|polite",
}


def extract_priorities(text: str) -> list[str]:
    return [a for a, pat in _PRIORITY.items() if re.search(pat, text, re.I)]


def extract_all(text: str) -> dict:
    per_meal, monthly = extract_budget(text)
    return {
        "diet": extract_diet(text), "budget_per_meal": per_meal, "max_monthly_price": monthly,
        "open_at": extract_open_at(text), "wants_monthly_plan": wants_monthly_plan(text),
        "priorities": extract_priorities(text), "meal": extract_meal(text), "dishes": extract_dishes(text),
    }
