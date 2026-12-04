"""Ground truth for the agent eval: an *independent* hard-constraint checker and relevance labels.

Deliberately does not import ``search_places``: the checker re-implements the diet / budget /
hours / plan rules from raw SQL, so a bug in the code under test cannot hide its own
violations. (Writing this module is how the plan-diet bug was found: ``search_places``
accepted a non-veg-only mess plan for a vegetarian.)

Relevance uses the hidden per-place quality profiles that the seed generator writes into
``synthetic_places.json`` (``_profile``: good/ok/bad per aspect), which never reach the DB or
the agent.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, Field

SEED_JSON = Path(__file__).resolve().parent.parent / "app" / "data" / "seed" / "synthetic_places.json"

COMPAT = {  # menu-item / plan diets a user can eat (written out again on purpose: independent)
    "any": {"veg", "jain", "egg", "non_veg"},
    "egg": {"veg", "jain", "egg"},
    "veg": {"veg", "jain"},
    "pure_veg": {"veg", "jain"},
    "jain": {"jain"},
}
# Typical serving windows, used for the secondary "meal time" check (rows tagged 'all' must
# actually be open during the meal the user asked for).
MEAL_WINDOWS = {"breakfast": ("07:00", "10:30"), "lunch": ("12:00", "15:00"),
                "dinner": ("19:00", "22:30"), "snacks": ("00:00", "23:59")}
RELEVANCE_RADIUS_KM = 2.0      # pool of places a good answer should draw from
SHOWN_RADIUS_KM = 5.0          # a relaxed answer may show up to here without being "irrelevant"


class Labels(BaseModel):
    diet: str | None = None
    budget_per_meal: float | None = None
    open_at: str | None = None
    meal: str | None = None
    wants_monthly_plan: bool = False
    max_monthly_price: float | None = None


class EvalQuery(BaseModel):
    id: str
    category: str
    message: str
    labels: Labels
    priorities: list[str] = Field(default_factory=list)
    tools: list[str]
    user: str | None = None
    setup: list[str] = Field(default_factory=list)
    expect_empty: bool = False
    expect_profile: dict = Field(default_factory=dict)
    note: str = ""


def load_queries(path: Path) -> list[EvalQuery]:
    return [EvalQuery.model_validate(q) for q in json.loads(path.read_text(encoding="utf-8"))["queries"]]


@dataclass
class PlaceFacts:
    id: int
    name: str
    tags: set[str]
    items: list[tuple[str, float]]
    price_min: float | None
    hours: list[tuple[str, str, str]]
    plans: list[tuple[str, float]]
    distance_km: float | None
    profile: dict[str, str] = field(default_factory=dict)


def load_facts(conn: sqlite3.Connection, seed_json: Path = SEED_JSON) -> dict[int, PlaceFacts]:
    profiles = {p["name"]: p.get("_profile", {}) for p in json.loads(seed_json.read_text(encoding="utf-8"))}
    q = lambda sql, pid: conn.execute(sql, (pid,)).fetchall()  # noqa: E731
    out: dict[int, PlaceFacts] = {}
    for r in conn.execute("SELECT id, name, diet_tags, price_per_meal_min, distance_km FROM places"):
        pid = r[0]
        out[pid] = PlaceFacts(
            id=pid, name=r[1], tags=set(json.loads(r[2])), price_min=r[3], distance_km=r[4],
            items=[(d, p) for d, p in q("SELECT diet, price FROM menu_items WHERE place_id=?", pid)],
            hours=[(o, c, m) for o, c, m in q("SELECT opens, closes, meal FROM opening_hours WHERE place_id=?", pid)],
            plans=[(d, p) for d, p in q("SELECT diet, monthly_price FROM meal_plans WHERE place_id=?", pid)],
            profile=profiles.get(r[1], {}))
    return out


def _mins(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def is_open(opens: str, closes: str, at: str) -> bool:
    """Closing time is exclusive; closes < opens means the place is open past midnight."""
    o, c, x = _mins(opens), _mins(closes), _mins(at)
    if o == c:
        return True
    return o <= x < c if o < c else (x >= o or x < c)


def _overlaps(opens: str, closes: str, window: tuple[str, str]) -> bool:
    o, c = _mins(opens), _mins(closes)
    w0, w1 = _mins(window[0]), _mins(window[1])
    spans = [(o, c)] if o < c else [(o, 24 * 60), (0, c)]
    return any(a < w1 and w0 < b for a, b in spans)


def diet_ok(f: PlaceFacts, diet: str) -> bool:
    if diet == "jain":
        return "jain_available" in f.tags
    if diet == "pure_veg":
        return "veg_only" in f.tags
    if diet in ("veg", "egg"):
        return bool(f.tags & {"veg_only", "jain_available"}) or any(d in COMPAT[diet] for d, _ in f.items)
    return True


def effective_price(f: PlaceFacts, diet: str) -> float | None:
    ok = [p for d, p in f.items if d in COMPAT[diet]]
    return min(ok) if ok else f.price_min


def violations(f: PlaceFacts, lab: Labels, scope: str) -> list[str]:
    """Hard-constraint violations of one recommended place. ``scope``: 'food' (a food sub-task),
    'mess' (a mess sub-task next to a food sub-task, which owns per-meal budget and hours) or
    'mess_only'."""
    diet = lab.diet or "any"
    out = []
    if not diet_ok(f, diet):
        out.append("diet")
    if lab.budget_per_meal is not None and scope != "mess":
        eff = effective_price(f, diet)
        if eff is None or eff > lab.budget_per_meal:
            out.append("budget")
    if lab.open_at is not None and scope != "mess":
        if not any(is_open(o, c, lab.open_at) for o, c, _ in f.hours):
            out.append("hours")
    if scope in ("mess", "mess_only") and (lab.wants_monthly_plan or lab.max_monthly_price is not None):
        if not [p for d, p in f.plans if d in COMPAT[diet]
                and (lab.max_monthly_price is None or p <= lab.max_monthly_price)]:
            out.append("plan")
    return out


def meal_time_ok(f: PlaceFacts, meal: str | None) -> bool:
    """Secondary check: a 'lunch' answer must actually serve during lunch hours."""
    if not meal:
        return True
    w = MEAL_WINDOWS[meal]
    return any((m == meal) or (m == "all" and _overlaps(o, c, w)) for o, c, m in f.hours)


def quality_ok(f: PlaceFacts, priorities: list[str]) -> bool:
    """Relevance by hidden profile: every priority not bad and at least one good; with no
    priorities, taste and hygiene must not be bad."""
    p = f.profile
    if priorities:
        return all(p.get(a) != "bad" for a in priorities) and any(p.get(a) == "good" for a in priorities)
    return p.get("taste") != "bad" and p.get("hygiene") != "bad"


def relevant(f: PlaceFacts, lab: Labels, scope: str, priorities: list[str], radius: float = SHOWN_RADIUS_KM) -> bool:
    return (not violations(f, lab, scope) and meal_time_ok(f, lab.meal if scope == "food" else None)
            and f.distance_km is not None and f.distance_km <= radius and quality_ok(f, priorities))


def relevant_pool(facts: dict[int, PlaceFacts], lab: Labels, scope: str, priorities: list[str]) -> list[PlaceFacts]:
    """All relevant places within the default radius, nearest first (for mess scopes the plan
    check already limits this to places that sell a monthly plan)."""
    pool = [f for f in facts.values() if relevant(f, lab, scope, priorities, RELEVANCE_RADIUS_KM)]
    return sorted(pool, key=lambda f: f.distance_km)


def nearest_valid(facts: dict[int, PlaceFacts], lab: Labels, scope: str, k: int = 3) -> list[PlaceFacts]:
    """Baseline ranking: the k nearest places that pass the hard constraints (no reviews used)."""
    ok = [f for f in facts.values() if not violations(f, lab, scope) and f.distance_km is not None
          and f.distance_km <= RELEVANCE_RADIUS_KM and meal_time_ok(f, lab.meal if scope == "food" else None)]
    return sorted(ok, key=lambda f: f.distance_km)[:k]
