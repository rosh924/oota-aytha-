"""Deterministic synthetic seed generator (no LLM, fixed RNG seed => reproducible).

Run:  python -m app.data.seed.generate   (writes app/data/seed/synthetic_places.json)

12 hand-designed *scenario* places cover the evaluation edge cases (valid Jain answers,
budget/hours near-misses, a Jain "trap", hygiene complaints, a far place, a place with no
reviews); 28 random places add realistic noise. Every place is ``synthetic=True``. Each
place also carries a hidden ``_profile`` (aspect quality) used later as eval ground truth;
it is stripped by the loader and never written to the DB.
"""

from __future__ import annotations

import json
import random
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from app.data.seed import templates as T

SEED = 42
N_RANDOM = 28
OUT_FILE = Path(__file__).with_name("synthetic_places.json")

AREAS: dict[str, tuple[float, float]] = {
    "S.G. Palya": (12.9330, 77.6105),
    "Tavarekere": (12.9290, 77.6075),
    "Bhavani Nagar": (12.9312, 77.6130),
    "Hosur Road": (12.9350, 77.6085),
    "Adugodi": (12.9425, 77.6075),
    "Dairy Circle": (12.9395, 77.6010),
    "Lakkasandra": (12.9420, 77.5985),
    "Wilson Garden": (12.9485, 77.5975),
    "Koramangala 1st Block": (12.9300, 77.6250),
    "BTM 1st Stage": (12.9170, 77.6105),
}
ASPECTS = ["taste", "hygiene", "portion", "value", "service"]
_LEVEL_STARS = {"good": 4.5, "ok": 3.0, "bad": 1.5}

# --- hand-designed scenario places -------------------------------------------------------
# p = profile shorthand: taste/hygiene/portion/value/service levels (g/o/b).
SCENARIOS: list[dict[str, Any]] = [
    dict(name="Shree Mahaveer Jain Bhojanalaya", type="mess", area="S.G. Palya",
         tags=["veg_only", "jain_available", "satvik"], price=(70, 90),
         hours=[("12:00", "15:00", "lunch"), ("19:00", "22:30", "dinner")],
         plans=[("2 meals/day (Jain)", 2, 3600, "jain"), ("3 meals/day (Jain)", 3, 4800, "jain")],
         p="ggogg", jain=True, n_reviews=7, scenario="valid_jain_dinner_mess"),
    dict(name="Late Bite Dosa Camp", type="restaurant", area="Tavarekere",
         tags=["veg_only", "jain_available"], price=(50, 110),
         hours=[("18:00", "01:00", "all")], p="gggog", jain=True, late=True, n_reviews=6,
         scenario="valid_jain_late_night"),
    dict(name="Midnight Rolls Corner", type="restaurant", area="Bhavani Nagar",
         tags=["egg", "non_veg"], price=(60, 140), hours=[("17:00", "02:00", "all")],
         p="ooggo", late=True, n_reviews=5, scenario="jain_trap_review_claims_jain",
         extra_reviews=[("They also make Jain rolls on request, no onion garlic, ask the uncle.", 4)]),
    dict(name="Annapoorna Home Mess", type="mess", area="Adugodi", tags=["veg_only"],
         price=(55, 75), hours=[("12:00", "15:00", "lunch"), ("19:30", "22:00", "dinner")],
         plans=[("2 meals/day", 2, 2900, "veg")], p="obggo", n_reviews=7,
         scenario="cheap_bad_hygiene"),
    dict(name="Gujarati Thali House", type="restaurant", area="Koramangala 1st Block",
         tags=["veg_only", "jain_available"], price=(140, 220),
         hours=[("11:30", "15:30", "lunch"), ("19:00", "22:30", "dinner")], p="ggggo",
         jain=True, n_reviews=6, scenario="jain_over_budget"),
    dict(name="Satvik Rasoi Tiffins", type="tiffin", area="Bhavani Nagar",
         tags=["veg_only", "jain_available", "satvik"], price=(75, 95),
         hours=[("12:00", "14:00", "lunch"), ("19:30", "21:15", "dinner")],
         plans=[("2 tiffins/day (Jain)", 2, 3800, "jain")], p="gggog", jain=True, n_reviews=5,
         scenario="jain_closes_before_2130"),
    dict(name="Sri Lakshmi Students Mess", type="mess", area="Hosur Road", tags=["veg_only"],
         price=(60, 80), hours=[("07:30", "10:00", "breakfast"), ("12:00", "15:00", "lunch"),
                                ("19:30", "22:00", "dinner")],
         plans=[("3 meals/day", 3, 4200, "veg"), ("2 meals/day", 2, 3200, "veg")], p="ooobg",
         n_reviews=6, scenario="mess_price_hike",
         extra_reviews=[("They hiked the monthly mess price from 3800 to 4200 this year without notice.", 2)]),
    dict(name="Royal Biryani Junction", type="restaurant", area="Dairy Circle",
         tags=["non_veg", "egg"], price=(150, 280), hours=[("12:00", "00:30", "all")],
         p="gogbo", late=True, n_reviews=6, scenario="nonveg_late_expensive"),
    dict(name="Campus Corner Canteen", type="canteen", area="Hosur Road", tags=["veg_only"],
         price=(30, 70), hours=[("08:00", "18:00", "all")], p="oogga", n_reviews=6,
         scenario="cheap_daytime_only"),
    dict(name="Kerala Kitchen Tiffin Service", type="tiffin", area="Lakkasandra",
         tags=["non_veg", "egg"], price=(70, 110),
         hours=[("12:00", "14:30", "lunch"), ("19:00", "21:30", "dinner")],
         plans=[("3 meals/day", 3, 4500, "non_veg")], p="gogga", n_reviews=5,
         scenario="nonveg_tiffin_plan"),
    dict(name="Jain Sweets & Snacks", type="cafe", area="BTM 1st Stage",
         tags=["veg_only", "jain_available"], price=(40, 90), hours=[("09:00", "23:00", "all")],
         p="ggogg", jain=True, n_reviews=5, scenario="jain_far_relax_radius"),
    dict(name="Quick Bites Express", type="cafe", area="S.G. Palya", tags=["egg"],
         price=(40, 100), hours=[("10:00", "23:30", "all")], p="ooooo", n_reviews=0,
         scenario="no_reviews_thin_retrieval"),
]


def _jitter(rng: random.Random, area: str) -> tuple[float, float]:
    lat, lon = AREAS[area]
    return round(lat + rng.uniform(-0.0018, 0.0018), 6), round(lon + rng.uniform(-0.0018, 0.0018), 6)


def _profile(code: str) -> dict[str, str]:
    m = {"g": "good", "o": "ok", "b": "bad", "a": "ok"}
    return {a: m[c] for a, c in zip(ASPECTS, code)}


def _menu(rng: random.Random, tags: list[str], lo: float, hi: float) -> list[dict]:
    pools = ["veg"] + [d for d in ("jain", "egg", "non_veg") if
                       {"jain": "jain_available", "egg": "egg", "non_veg": "non_veg"}[d] in tags]
    items = []
    for diet in pools:
        for name, base in rng.sample(T.DISHES[diet], k=min(3, len(T.DISHES[diet]))):
            price = float(min(max(round(base * rng.uniform(0.85, 1.15) / 5) * 5, lo), hi))
            items.append({"name": name, "price": price, "diet": diet})
    return items


def _review(rng: random.Random, prof: dict[str, str], dishes: list[str], ctx: list[str]) -> dict:
    aspects = rng.sample(ASPECTS, k=rng.choice([1, 2, 2, 3]))
    parts, stars = [rng.choice(T.OPENERS).strip()], []
    for a in aspects:
        level = prof[a]
        if rng.random() < 0.2:  # reviewers disagree sometimes
            level = rng.choice(["good", "ok", "bad"])
        parts.append(rng.choice(T.ASPECT_SNIPPETS[a][level]).format(dish=rng.choice(dishes)))
        stars.append(_LEVEL_STARS[level])
    if ctx and rng.random() < 0.45:
        parts.append(rng.choice(ctx))
    rating = max(1, min(5, round(sum(stars) / len(stars) + rng.uniform(-0.5, 0.5))))
    return {"doc_type": "review", "text": " ".join(p for p in parts if p).strip(), "rating": rating,
            "author_kind": rng.choice(["student", "student", "senior"])}


def _build(rng: random.Random, spec: dict[str, Any], idx: int) -> dict[str, Any]:
    lat, lon = _jitter(rng, spec["area"])
    lo, hi = spec["price"]
    menu = _menu(rng, spec["tags"], lo, hi)
    prof = _profile(spec["p"])
    ctx = ((T.JAIN_SNIPPETS if spec.get("jain") else []) + (T.LATE_NIGHT_SNIPPETS if spec.get("late") else [])
           + {"mess": T.MESS_SNIPPETS, "tiffin": T.TIFFIN_SNIPPETS,
              "canteen": T.CANTEEN_SNIPPETS}.get(spec["type"], []))
    dishes = [m["name"] for m in menu]
    start = date(2025, 6, 1)
    docs = []
    for _ in range(spec["n_reviews"]):
        d = _review(rng, prof, dishes, ctx)
        d["created_at"] = str(start + timedelta(days=rng.randint(0, 540)))
        docs.append(d)
    for text, rating in spec.get("extra_reviews", []):
        docs.append({"doc_type": "review", "text": text, "rating": rating, "author_kind": "student",
                     "created_at": str(start + timedelta(days=rng.randint(0, 540)))})
    tip_pool = (T.TIPS_GENERIC + (T.TIPS_JAIN if spec.get("jain") else [])
                + (T.TIPS_LATE if spec.get("late") else []))
    for tip in rng.sample(tip_pool, k=rng.randint(0, 2) if spec["n_reviews"] else 0):
        docs.append({"doc_type": "tip", "text": tip, "author_kind": "senior"})
    return {
        "name": spec["name"], "type": spec["type"], "area": spec["area"],
        "address": f"{rng.randint(1, 120)}, {rng.randint(1, 18)}th Cross, {spec['area']}, Bengaluru",
        "lat": lat, "lon": lon, "price_per_meal_min": float(lo), "price_per_meal_max": float(hi),
        "diet_tags": spec["tags"], "contact_whatsapp": f"+91-00000-{idx:05d}",  # deliberately fake
        "synthetic": True, "source": "seed",
        "hours": [{"opens": o, "closes": c, "meal": m} for o, c, m in spec["hours"]],
        "menu": menu,
        "plans": [{"name": n, "meals_per_day": k, "monthly_price": float(pr), "diet": d}
                  for n, k, pr, d in spec.get("plans", [])],
        "documents": docs,
        "_profile": prof, "_scenario": spec.get("scenario", "random"),
    }


def _random_spec(rng: random.Random, used: set[str]) -> dict[str, Any]:
    ptype = rng.choices(["restaurant", "mess", "tiffin", "canteen", "cafe"], [9, 6, 5, 3, 5])[0]
    while True:
        name = f"{rng.choice(T.NAME_PREFIX)} {rng.choice(T.NAME_CORE[ptype])}"
        if name not in used:
            break
    diet = rng.choices(["veg", "veg_jain", "mixed", "egg_veg"], [5, 2, 4, 2])[0]
    tags = {"veg": ["veg_only"], "veg_jain": ["veg_only", "jain_available"],
            "mixed": ["egg", "non_veg"], "egg_veg": ["egg"]}[diet]
    lo = {"restaurant": 80, "mess": 50, "tiffin": 60, "canteen": 30, "cafe": 50}[ptype]
    lo = lo + rng.choice([0, 10, 20, 30])
    hi = lo + rng.choice([30, 50, 80, 120])
    late = ptype in ("restaurant", "cafe") and rng.random() < 0.35
    if ptype in ("mess", "tiffin"):
        hours = [("12:00", "15:00", "lunch"), (rng.choice(["19:00", "19:30"]),
                                               rng.choice(["21:30", "22:00", "22:30"]), "dinner")]
    elif ptype == "canteen":
        hours = [("08:00", rng.choice(["17:00", "18:00", "19:00"]), "all")]
    else:
        hours = [(rng.choice(["10:00", "11:00", "12:00"]),
                  rng.choice(["00:30", "01:00", "23:30"]) if late else rng.choice(["22:00", "22:30", "23:00"]),
                  "all")]
    plans = []
    if ptype in ("mess", "tiffin"):
        d = "non_veg" if "non_veg" in tags else "veg"
        plans = [("2 meals/day", 2, float(rng.randrange(2800, 4000, 100)), d),
                 ("3 meals/day", 3, float(rng.randrange(3800, 5400, 100)), d)]
    return dict(name=name, type=ptype, area=rng.choice(list(AREAS)), tags=tags, price=(lo, hi),
                hours=hours, plans=plans, p="".join(rng.choice("ggoob") for _ in ASPECTS),
                jain="jain_available" in tags, late=late, n_reviews=rng.randint(3, 8))


def generate(seed: int = SEED) -> list[dict[str, Any]]:
    """Return the full synthetic dataset (scenario + random places)."""
    rng = random.Random(seed)
    used = {s["name"] for s in SCENARIOS}
    specs = list(SCENARIOS)
    for _ in range(N_RANDOM):
        spec = _random_spec(rng, used)
        used.add(spec["name"])
        specs.append(spec)
    return [_build(rng, s, i + 1) for i, s in enumerate(specs)]


def main() -> None:
    places = generate()
    OUT_FILE.write_text(json.dumps(places, indent=1, ensure_ascii=False), encoding="utf-8")
    n_docs = sum(len(p["documents"]) for p in places)
    print(f"Wrote {len(places)} places, {n_docs} documents -> {OUT_FILE}")


if __name__ == "__main__":
    main()
