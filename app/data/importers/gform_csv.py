"""Importer for the Google Form CSV export ("add a place" form filled by students).

Google Forms uses the full question text as the column header, which we do not control,
so headers are matched to canonical fields through an alias table (exact normalised match
first, then substring). A JSON ``{header: field}`` override can be passed for odd forms.

Each row becomes a :class:`PlaceIn` and goes through :func:`upsert_place`, so repeated
submissions of the same place merge (new review appended, existing facts kept).
Bad rows are reported, never fatal.
"""

from __future__ import annotations

import csv
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from app.core.enums import DietTag, DocType, ItemDiet, PlaceType, Source
from app.core.models import DocumentIn, MealPlanIn, OpeningHoursIn, PlaceIn
from app.data.db import transaction
from app.data.repository import add_menu_text_documents, upsert_place

FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "timestamp": ("timestamp",),
    "name": ("name of the place", "place name", "name"),
    "type": ("type of place", "type", "category"),
    "area": ("area", "locality", "neighbourhood", "neighborhood"),
    "location": ("lat/lon", "lat, lon", "coordinates", "google maps link", "location"),
    "lat": ("latitude", "lat"),
    "lon": ("longitude", "lon", "lng"),
    "address": ("address",),
    "price_per_meal": ("price per meal", "cost per meal", "price"),
    "monthly_plan_price": ("monthly plan price", "monthly plan", "monthly price", "mess plan"),
    "meals_per_day": ("meals per day",),
    "open_time": ("opening time", "open time", "opens"),
    "close_time": ("closing time", "close time", "closes"),
    "diet_options": ("diet options", "diet", "food type", "veg/non-veg"),
    "menu_photo": ("menu photo", "menu"),
    "review": ("review", "your review", "comments", "experience"),
    "rating": ("rating", "stars", "overall rating"),
}

_TYPE_SYNONYMS = {
    "mess": PlaceType.MESS, "tiffin": PlaceType.TIFFIN, "dabba": PlaceType.TIFFIN,
    "canteen": PlaceType.CANTEEN, "cafe": PlaceType.CAFE, "café": PlaceType.CAFE,
    "restaurant": PlaceType.RESTAURANT, "hotel": PlaceType.RESTAURANT,
    "darshini": PlaceType.RESTAURANT, "dhaba": PlaceType.RESTAURANT,
}
_NUM = r"\d+(?:\.\d+)?"


def _norm(h: str) -> str:
    return " ".join(re.sub(r"[^\w/,.\- ]", " ", h.lower()).split())


def map_headers(headers: list[str], override: dict[str, str] | None = None) -> dict[str, str]:
    """Map CSV header -> canonical field. Each field is assigned to at most one header."""
    mapping: dict[str, str] = dict(override or {})
    taken = set(mapping.values())
    for exact in (True, False):
        for field_name, aliases in FIELD_ALIASES.items():
            if field_name in taken:
                continue
            # aliases are ordered most-specific first; try each alias against all headers
            hit = next((h for a in aliases for h in headers if h not in mapping
                        and (_norm(h) == a if exact else a in _norm(h))), None)
            if hit is not None:
                mapping[hit] = field_name
                taken.add(field_name)
    return mapping


def parse_price_range(text: str) -> tuple[float, float] | None:
    """``"₹80-120"`` -> (80, 120); ``"Rs. 100"`` -> (100, 100); empty -> None."""
    nums = [float(x) for x in re.findall(_NUM, text.replace(",", ""))]
    if not nums:
        return None
    return min(nums[:2]), max(nums[:2])


def parse_location(text: str) -> tuple[float, float] | None:
    """Extract ``lat, lon`` from "12.93, 77.61" or a Google Maps URL (``@lat,lon`` / ``q=lat,lon``)."""
    # decimals required in both parts, so "14, 3rd Cross" is not read as coordinates
    m = re.search(r"(-?\d{1,3}\.\d+)\s*,\s*(-?\d{1,3}\.\d+)", text)
    if not m:
        return None
    lat, lon = float(m[1]), float(m[2])
    return (lat, lon) if -90 <= lat <= 90 and -180 <= lon <= 180 else None


def parse_diet(text: str) -> list[DietTag]:
    """Multi-select answer -> diet tags. Handles 'non-veg' before 'veg' to avoid false matches."""
    t = text.lower()
    tags: set[DietTag] = set()
    if re.search(r"non[\s\-]?veg", t):
        tags.add(DietTag.NON_VEG)
        t = re.sub(r"non[\s\-]?veg\w*", " ", t)
    if re.search(r"pure veg|veg only|only veg|vegetarian only|\bveg\b", t) and DietTag.NON_VEG not in tags:
        tags.add(DietTag.VEG_ONLY)
    if "jain" in t:
        tags.add(DietTag.JAIN_AVAILABLE)
    if "satvik" in t or "sattvic" in t:
        tags.add(DietTag.SATVIK)
    if "egg" in t:
        tags.add(DietTag.EGG)
        tags.discard(DietTag.VEG_ONLY)
    return sorted(tags)


def parse_type(text: str) -> PlaceType:
    t = text.lower()
    for key, ptype in _TYPE_SYNONYMS.items():
        if key in t:
            return ptype
    raise ValueError(f"unknown place type {text!r}")


def parse_timestamp(text: str) -> str | None:
    for fmt in ("%m/%d/%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text.strip(), fmt).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
    return None


def row_to_place(row: dict[str, str]) -> tuple[PlaceIn, list[str]]:
    """Convert one canonicalised row into a PlaceIn. Returns (place, warnings)."""
    g = lambda k: (row.get(k) or "").strip()  # noqa: E731
    warnings: list[str] = []
    lat = lon = None
    if g("lat") and g("lon"):
        lat, lon = float(g("lat")), float(g("lon"))
    elif loc := parse_location(g("location")):
        lat, lon = loc
    address = g("address") or ("" if lat is not None else g("location"))
    if lat is None:
        warnings.append(f"{g('name')}: no coordinates, needs geocoding (excluded from distance filters)")

    tags = parse_diet(g("diet_options"))
    price = parse_price_range(g("price_per_meal"))
    hours = []
    if g("open_time") and g("close_time"):
        hours.append(OpeningHoursIn(opens=g("open_time"), closes=g("close_time")))
    plans = []
    if monthly := parse_price_range(g("monthly_plan_price")):
        diet = ItemDiet.NON_VEG if DietTag.NON_VEG in tags else ItemDiet.VEG
        mpd = int(float(g("meals_per_day"))) if g("meals_per_day") else 2
        plans.append(MealPlanIn(name=f"{mpd} meals/day", meals_per_day=mpd,
                                monthly_price=monthly[0], diet=diet))
    docs = []
    if len(g("review")) >= 3:
        docs.append(DocumentIn(doc_type=DocType.REVIEW, text=g("review"),
                               rating=float(g("rating")) if g("rating") else None,
                               created_at=parse_timestamp(g("timestamp"))))
    place = PlaceIn(
        name=g("name"), type=parse_type(g("type")), area=g("area") or "Unknown", address=address,
        lat=lat, lon=lon, price_per_meal_min=price[0] if price else None,
        price_per_meal_max=price[1] if price else None, diet_tags=tags,
        menu_photo_url=g("menu_photo") or None, synthetic=False, source=Source.GFORM,
        hours=hours, plans=plans, documents=docs,
    )
    return place, warnings


@dataclass
class ImportReport:
    rows: int = 0
    places_created: int = 0
    places_merged: int = 0
    docs_added: int = 0
    menu_docs: int = 0
    unmapped_headers: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def import_csv(
    conn: sqlite3.Connection, path: Path, header_override: dict[str, str] | None = None,
    dry_run: bool = False,
) -> ImportReport:
    """Import a Google Form CSV export. With ``dry_run`` rows are validated but not written."""
    rep = ImportReport()
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        mapping = map_headers(reader.fieldnames or [], header_override)
        rep.unmapped_headers = [h for h in reader.fieldnames or [] if h not in mapping]
        raw_rows = list(reader)
    rows: list[dict[str, str] | None] = []
    for i, r in enumerate(raw_rows, start=2):
        # csv puts surplus cells under key None: a header/row column-count mismatch
        if None in r or any(v is None for v in r.values()):
            rep.errors.append(f"row {i}: column count does not match header (unquoted comma?)")
            rows.append(None)
        else:
            rows.append({mapping[k]: v for k, v in r.items() if k in mapping})
    with transaction(conn):
        for i, row in enumerate(rows, start=2):  # row 1 is the header
            rep.rows += 1
            if row is None:
                continue
            try:
                place, warns = row_to_place(row)
            except (ValidationError, ValueError) as e:
                if isinstance(e, ValidationError):
                    msg = "; ".join(f"{'.'.join(map(str, x['loc'])) or 'row'}: {x['msg']}"
                                    for x in e.errors())
                else:
                    msg = str(e)
                rep.errors.append(f"row {i}: {msg}")
                continue
            rep.warnings.extend(warns)
            if dry_run:
                continue
            res = upsert_place(conn, place)
            rep.places_created += res.created
            rep.places_merged += not res.created
            rep.docs_added += res.docs_added
            rep.warnings.extend(res.conflicts)
        if not dry_run:
            rep.menu_docs = add_menu_text_documents(conn)
    return rep
