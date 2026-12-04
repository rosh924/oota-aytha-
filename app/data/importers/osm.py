"""Import real food places from OpenStreetMap (Overpass API) into ``PlaceIn`` records.

OpenStreetMap data is open (ODbL): reusable with attribution ("© OpenStreetMap contributors").
This is the only external place source: no Zomato/Swiggy/Google scraping.

What OSM gives near S.G. Palya: name, position, type and often cuisine; rarely opening hours
or a vegetarian tag; never prices or reviews. Hard facts are taken **only when OSM states them
explicitly** (``diet:vegetarian=only``, a simple ``opening_hours`` value). Nothing is inferred
from a name ("Bhavan", "Udupi") or a cuisine: an unknown diet, price or hour stays unknown, and
the hard filters in ``retrieval.place_search`` then exclude the place rather than guess.
"""

from __future__ import annotations

import json
import logging
import math
import re
import time
from collections import Counter
from dataclasses import dataclass, field

import httpx

from app.core.enums import AuthorKind, DietTag, DocType, PlaceType, Source
from app.core.geo import haversine_km
from app.core.models import DocumentIn, OpeningHoursIn, PlaceIn

log = logging.getLogger(__name__)

OVERPASS_URLS = ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter")
USER_AGENT = "oota-aytha-student-project/0.4 (food finder for CHRIST University students)"
FOOD_AMENITIES = ("restaurant", "cafe", "fast_food", "food_court", "canteen")
AREA_PLACES = ("suburb", "neighbourhood", "quarter")
ATTRIBUTION = "Map data © OpenStreetMap contributors (ODbL)"

#: Local names students use for OSM neighbourhood names (S.G. Palya = Sadduguntepalya).
AREA_ALIASES = {"sadgunte palya": "S.G. Palya", "sadduguntepalya": "S.G. Palya", "sg palya": "S.G. Palya"}
_BLOCK = re.compile(r"\s+(?:\d+(?:st|nd|rd|th|T)?|East|West|1|2)?\s*(?:Block|Phase|Stage|Sector)$|\s+(?:1st|2nd|3rd|\d+th)\s+(?:Block|Phase|Stage)$", re.I)


def area_name(raw: str) -> str:
    """Coarse, student-friendly area: alias known local names, merge 'Koramangala 7th Block' -> 'Koramangala'."""
    name = raw.strip()
    if name.lower() in AREA_ALIASES:
        return AREA_ALIASES[name.lower()]
    for _ in range(2):
        name = _BLOCK.sub("", name).strip()
    name = re.sub(r"\s+Layout\s+\d+(?:st|nd|rd|th)?$", " Layout", name)
    return AREA_ALIASES.get(name.lower(), name) or raw


_TYPE = {"restaurant": PlaceType.RESTAURANT, "fast_food": PlaceType.RESTAURANT, "food_court": PlaceType.RESTAURANT,
         "cafe": PlaceType.CAFE, "canteen": PlaceType.CANTEEN}


def build_query(lat: float, lon: float, radius_m: int) -> str:
    """One Overpass request: food amenities within ``radius_m`` plus neighbourhood names around them."""
    amen = "|".join(FOOD_AMENITIES)
    areas = "|".join(AREA_PLACES)
    return (f'[out:json][timeout:90];('
            f'nwr["amenity"~"^({amen})$"](around:{radius_m},{lat},{lon});'
            f'node["place"~"^({areas})$"](around:{radius_m + 2500},{lat},{lon});'
            f');out center tags;')


def fetch(query: str, retries: int = 4, timeout: float = 120.0) -> dict:
    """POST to Overpass with exponential backoff, alternating between the public mirrors."""
    delay, last = 5.0, None
    for attempt in range(retries * len(OVERPASS_URLS)):
        url = OVERPASS_URLS[attempt % len(OVERPASS_URLS)]
        try:
            r = httpx.post(url, data={"data": query}, headers={"User-Agent": USER_AGENT}, timeout=timeout)
            if r.status_code == 200 and r.text.lstrip().startswith("{"):
                return r.json()
            last = f"{url}: HTTP {r.status_code} {r.text[:80]!r}"
        except httpx.HTTPError as e:
            last = f"{url}: {e}"
        log.warning("Overpass busy (%s); retrying in %.0fs", last, delay)
        time.sleep(delay)
        delay = min(delay * 2, 60)
    raise RuntimeError(f"Overpass unavailable after retries: {last}")


# ---------------------------------------------------------------------------- tag parsing
_RANGE = r"(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})"
_SIMPLE_HOURS = re.compile(rf"^(?:(?:Mo-Su|Mo-Su,PH|daily)\s+)?{_RANGE}(?:\s*,\s*{_RANGE})*$", re.I)


def parse_hours(value: str | None) -> list[OpeningHoursIn]:
    """Only same-every-day hours are taken ("10:00-23:00", "Mo-Su 07:30-21:00", "08:00-12:00, 17:00-21:00",
    "24/7"). Day-specific or free-text values return [] (unknown), never a guess."""
    if not value:
        return []
    v = value.strip()
    if v == "24/7":
        return [OpeningHoursIn(opens="00:00", closes="00:00")]
    if not _SIMPLE_HOURS.match(v):
        return []
    out = []
    for o, c in re.findall(_RANGE, v):
        if c == "24:00":
            c = "00:00"
        try:
            out.append(OpeningHoursIn(opens=o, closes=c))
        except ValueError:
            return []
    return out


def diet_tags(tags: dict[str, str]) -> list[DietTag]:
    """Only explicit OSM diet tags. ``diet:vegetarian=yes`` (veg options exist) is not enough for
    the veg-only tag and is deliberately not mapped."""
    out: list[DietTag] = []
    if tags.get("diet:vegetarian") == "only" or tags.get("diet:vegan") == "only":
        out.append(DietTag.VEG_ONLY)
    if tags.get("diet:jain") in ("yes", "only"):
        out.append(DietTag.JAIN_AVAILABLE)
    return out


def _address(tags: dict[str, str]) -> str:
    parts = [tags.get("addr:housenumber", ""), tags.get("addr:street", ""), tags.get("addr:suburb", "")]
    return ", ".join(p for p in (x.strip() for x in parts) if p)


def _cuisine_doc(name: str, amenity: str, tags: dict[str, str]) -> DocumentIn | None:
    cuisine = tags.get("cuisine")
    if not cuisine:
        return None
    kinds = ", ".join(c.strip().replace("_", " ") for c in cuisine.split(";") if c.strip())
    kind = amenity.replace("_", " ")
    return DocumentIn(doc_type=DocType.TIP, author_kind=AuthorKind.OSM,
                      text=f"OpenStreetMap listing: {name} is a {kind} serving {kinds}.")


# ---------------------------------------------------------------------------- conversion
@dataclass
class OsmImport:
    places: list[PlaceIn] = field(default_factory=list)
    skipped: Counter = field(default_factory=Counter)
    areas: list[str] = field(default_factory=list)


def _coords(el: dict) -> tuple[float, float] | None:
    if "lat" in el:
        return el["lat"], el["lon"]
    c = el.get("center")
    return (c["lat"], c["lon"]) if c else None


def to_places(data: dict, campus: tuple[float, float], radius_m: int) -> OsmImport:
    """Convert an Overpass JSON response to ``PlaceIn`` records (nearest neighbourhood as area)."""
    res = OsmImport()
    areas = [(area_name(e["tags"]["name"]), e["lat"], e["lon"]) for e in data.get("elements", [])
             if e.get("tags", {}).get("place") in AREA_PLACES and e["tags"].get("name") and "lat" in e]
    res.areas = sorted({a[0] for a in areas})
    seen: Counter[str] = Counter()
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        amenity = tags.get("amenity")
        if amenity not in FOOD_AMENITIES:
            continue
        name = (tags.get("name:en") or tags.get("name") or "").strip()
        pos = _coords(el)
        if len(name) < 2:
            res.skipped["no name"] += 1
            continue
        if pos is None:
            res.skipped["no position"] += 1
            continue
        if haversine_km(*campus, *pos) * 1000 > radius_m * 1.05:
            res.skipped["outside radius"] += 1
            continue
        area = (min(areas, key=lambda a: math.dist(pos, a[1:]))[0] if areas else "Near CHRIST")
        seen[f"{name.lower()}|{area.lower()}"] += 1
        n = seen[f"{name.lower()}|{area.lower()}"]
        if n > 1:  # two branches of a chain in one neighbourhood: keep both, distinguishable
            street = tags.get("addr:street")
            name = f"{name} ({street})" if street else f"{name} #{n}"
        ptype = _TYPE[amenity]
        if re.search(r"\bmess\b", name, re.I):          # the name itself says what it is
            ptype = PlaceType.MESS
        elif re.search(r"\bcanteen\b", name, re.I):
            ptype = PlaceType.CANTEEN
        doc = _cuisine_doc(name, amenity, tags)
        try:
            res.places.append(PlaceIn(
                name=name, type=ptype, area=area, address=_address(tags), lat=pos[0], lon=pos[1],
                diet_tags=diet_tags(tags), hours=parse_hours(tags.get("opening_hours")),
                documents=[doc] if doc else [], synthetic=False, source=Source.OSM,
                menu_photo_url=None))
        except ValueError as e:
            res.skipped[f"invalid: {e}"] += 1
    return res


def load_snapshot(path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)
