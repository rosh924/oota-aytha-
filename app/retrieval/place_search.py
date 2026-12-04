"""Structured place search: the hard-constraint gate in front of RAG.

Facts (diet tags, prices, hours, distance) are checked deterministically in code, never
by the LLM. Only places that pass go on to review retrieval, so a review that *says*
"Jain food available" cannot smuggle an untagged place into a Jain answer.

SQL does the cheap scoping (module, place type); the constraint checks run in Python
because midnight-wrapping hours and diet-aware pricing are clearer there, and the corpus
is small (hundreds to low thousands of places). Every failed check is counted, and
places failing exactly one check are returned as *near misses*, which lets the agent
explain results ("3 more places are 2.4 km away") or relax a soft constraint.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter

from app.core.dishes import dishes_in, expand
from app.core.enums import COMPATIBLE_ITEM_DIETS, DietReq, DietTag
from app.core.geo import haversine_km
from app.core.schemas import (
    MealPlanSummary,
    NearMiss,
    PlaceFilters,
    PlaceSearchResult,
    PlaceSummary,
)
from app.core.timeutils import is_open_at, serves_during

#: Constraints the agent may relax; everything else is hard and never relaxed.
SOFT_CONSTRAINTS = frozenset({"distance"})


def _diet_ok(diet: DietReq, tags: set[str], item_diets: set[str]) -> bool:
    if diet == DietReq.JAIN:
        return DietTag.JAIN_AVAILABLE in tags
    if diet == DietReq.PURE_VEG:
        return DietTag.VEG_ONLY in tags
    if diet in (DietReq.VEG, DietReq.EGG):
        veg_evidence = bool(tags & {DietTag.VEG_ONLY, DietTag.JAIN_AVAILABLE}) or bool(
            item_diets & COMPATIBLE_ITEM_DIETS[diet])
        return veg_evidence
    return True


def effective_price(diet: DietReq, items: list[sqlite3.Row], price_min: float | None) -> float | None:
    """Cheapest menu item the user can actually eat; falls back to the place's min price.

    A Gujarati restaurant with ₹60 chaas but a ₹140 Jain thali should not pass a
    "Jain under ₹100" query just because its *cheapest* item is ₹60.
    """
    ok = [r["price"] for r in items if r["diet"] in COMPATIBLE_ITEM_DIETS[diet]]
    return min(ok) if ok else price_min


def _hours_ok(f: PlaceFilters, hours: list[sqlite3.Row]) -> bool:
    if f.open_at is None and f.meal is None:
        return True
    rows = [h for h in hours if f.weekday is None or h["weekday"] in (None, f.weekday)]
    if f.meal is not None:  # a row for this meal, or an every-meal row that is open during it
        rows = [h for h in rows if h["meal"] == f.meal.value
                or (h["meal"] == "all" and serves_during(h["opens"], h["closes"], f.meal.value))]
    if f.open_at is None:
        return bool(rows)
    return any(is_open_at(h["opens"], h["closes"], f.open_at) for h in rows)


def _summary(p: sqlite3.Row, dist: float | None, eff: float | None, hours: list[sqlite3.Row],
             plans: list[sqlite3.Row]) -> PlaceSummary:
    return PlaceSummary(
        id=p["id"], name=p["name"], type=p["type"], area=p["area"], lat=p["lat"], lon=p["lon"],
        distance_km=None if dist is None else round(dist, 2),
        price_min=p["price_per_meal_min"], price_max=p["price_per_meal_max"], effective_price=eff,
        diet_tags=json.loads(p["diet_tags"]),
        hours=[f"{h['opens']}-{h['closes']} ({h['meal']})" for h in hours],
        plans=[MealPlanSummary(name=x["name"], meals_per_day=x["meals_per_day"],
                               monthly_price=x["monthly_price"], diet=x["diet"]) for x in plans],
        contact_whatsapp=p["contact_whatsapp"], synthetic=bool(p["synthetic"]),
    )


def _group(conn: sqlite3.Connection, table: str, ids: list[int]) -> dict[int, list[sqlite3.Row]]:
    out: dict[int, list[sqlite3.Row]] = {i: [] for i in ids}
    if ids:
        q = f"SELECT * FROM {table} WHERE place_id IN ({','.join('?' * len(ids))}) ORDER BY id"
        for r in conn.execute(q, ids):
            out[r["place_id"]].append(r)
    return out


def _dish_matches(conn: sqlite3.Connection, places: list[sqlite3.Row], items: dict[int, list[sqlite3.Row]],
                  terms: list[str]) -> dict[int, list[str]]:
    """place_id -> requested dishes found in its name, menu items or documents (reviews, menu text,
    OpenStreetMap cuisine listing)."""
    if not terms:
        return {}
    docs: dict[int, list[str]] = {}
    for r in conn.execute("SELECT place_id, text FROM documents"):
        docs.setdefault(r["place_id"], []).append(r["text"])
    return {p["id"]: dishes_in(" ".join([p["name"], *(i["name"] for i in items[p["id"]]), *docs.get(p["id"], [])]), terms)
            for p in places}


def search_places(conn: sqlite3.Connection, f: PlaceFilters) -> PlaceSearchResult:
    """Return places satisfying all constraints in ``f``: dish matches first (if ``prefer_dishes``),
    then nearest first. The dish preference only orders; it never excludes a place."""
    campus = conn.execute("SELECT lat, lon FROM campuses WHERE id=?", (f.campus,)).fetchone()
    if campus is None:
        raise ValueError(f"unknown campus {f.campus!r}")
    sql, args = "SELECT * FROM places WHERE module=?", [f.module]
    if f.place_types:
        sql += f" AND type IN ({','.join('?' * len(f.place_types))})"
        args += [t.value for t in f.place_types]
    places = conn.execute(sql, args).fetchall()
    ids = [p["id"] for p in places]
    hours, items, plans = (_group(conn, t, ids) for t in ("opening_hours", "menu_items", "meal_plans"))
    dishes = _dish_matches(conn, places, items, expand(f.prefer_dishes))

    passed: list[PlaceSummary] = []
    near: list[NearMiss] = []
    excluded: Counter[str] = Counter()
    for p in places:
        pid = p["id"]
        tags = set(json.loads(p["diet_tags"]))
        dist = (haversine_km(campus["lat"], campus["lon"], p["lat"], p["lon"])
                if p["lat"] is not None else None)
        eff = effective_price(f.diet, items[pid], p["price_per_meal_min"])
        failed: list[str] = []
        if not _diet_ok(f.diet, tags, {r["diet"] for r in items[pid]}):
            failed.append("diet")
        if f.budget_per_meal is not None and (
            (eff is None and not f.include_unknown_price) or (eff is not None and eff > f.budget_per_meal)
        ):
            failed.append("budget")
        if not _hours_ok(f, hours[pid]):
            failed.append("hours")
        # A plan counts only if the user can eat it: a vegetarian can't use a non-veg-only plan
        # even when the place also sells veg items (found while writing the eval's independent
        # checker; Kerala Kitchen's only plan is non-veg).
        diet_plans = [x for x in plans[pid] if x["diet"] in COMPATIBLE_ITEM_DIETS[f.diet]]
        if f.needs_monthly_plan or f.max_monthly_price is not None:
            ok_plans = [x for x in diet_plans if f.max_monthly_price is None
                        or x["monthly_price"] <= f.max_monthly_price]
            if not ok_plans:
                failed.append("plan")
        if f.max_distance_km is not None and (dist is None or dist > f.max_distance_km):
            failed.append("distance")

        summary = _summary(p, dist, eff, hours[pid], diet_plans)  # only plans the user can eat
        summary.matched_dishes = dishes.get(pid, [])
        excluded.update(failed)
        if not failed:
            passed.append(summary)
        elif len(failed) == 1:
            near.append(NearMiss(place=summary, failed=failed[0]))

    key = lambda s: (-len(s.matched_dishes), s.distance_km if s.distance_km is not None else 1e9,  # noqa: E731
                     s.effective_price or 0)
    passed.sort(key=key)
    near.sort(key=lambda n: key(n.place))
    return PlaceSearchResult(places=passed[: f.limit], considered=len(places), matched=len(passed),
                             excluded=dict(excluded), near_misses=near)
