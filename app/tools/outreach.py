"""Action tools: WhatsApp draft, visit checklist, calendar stub.

Nothing is ever sent or booked: drafts are text plus a ``wa.me`` link the student taps
themselves; the calendar tool only returns an .ics payload.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Literal
from urllib.parse import quote

from pydantic import BaseModel

from app.core.schemas import PlaceSummary

Intent = Literal["ask_availability", "ask_trial_meal", "ask_jain_options", "ask_plan_details"]


class MessageDraft(BaseModel):
    place_id: int
    to: str | None
    text: str
    whatsapp_link: str | None
    warning: str = ""


def _diet_line(diet: str | None) -> str:
    return {
        "jain": " I follow a Jain diet (no onion, garlic or root vegetables).",
        "pure_veg": " I eat only pure-veg food.",
        "veg": " I am vegetarian.",
        "egg": " I eat vegetarian food and eggs.",
    }.get(diet or "", "")


def draft_message(place: PlaceSummary, intent: Intent, diet: str | None = None,
                  student_name: str = "") -> MessageDraft:
    """Polite, templated WhatsApp message (deterministic: no facts invented by an LLM)."""
    me = f"I'm {student_name}, a" if student_name else "I'm a"
    d = _diet_line(diet)
    body = {
        "ask_plan_details": (f"Could you share the monthly plan details: price, timings, the weekly "
                             f"menu and whether there is a trial week?{d}"),
        "ask_trial_meal": f"Can I come for a trial meal this week before joining?{d}",
        "ask_jain_options": ("Do you make Jain food daily, and does it need to be ordered in advance?"
                             f"{d}"),
        "ask_availability": f"Are you open today, and until what time?{d}",
    }[intent]
    text = f"Hello! {me} student at CHRIST University. {body} Thank you!"
    digits = re.sub(r"\D", "", place.contact_whatsapp or "")
    fake = place.synthetic or not digits or set(digits[2:]) <= {"0"} or digits[2:7] == "00000"
    link = None if fake else f"https://wa.me/{digits}?text={quote(text)}"
    warning = ("Synthetic demo place: contact number is fake, so no link was generated."
               if place.synthetic else ("" if link else "No valid WhatsApp number on record."))
    return MessageDraft(place_id=place.id, to=place.contact_whatsapp, text=text,
                        whatsapp_link=link, warning=warning)


class Checklist(BaseModel):
    place_id: int
    items: list[str]


_BY_ASPECT = {
    "hygiene": ["Look at the kitchen: clean floor, covered food, no pests",
                "Ask about the drinking water (RO/filtered?)",
                "Check how plates are washed and whether staff wear caps/gloves"],
    "taste": ["Try one regular meal (not a special) before paying"],
    "portion": ["Ask if rice/chapati/sambar refills are unlimited"],
    "value": ["Confirm what the price includes (curd, sweet, extras) and whether it changed recently"],
    "service": ["Note waiting time at peak hours (1-2 PM / 8-9 PM)"],
}


def visit_checklist(place: PlaceSummary, priorities: list[str], diet: str | None = None) -> Checklist:
    items: list[str] = []
    for a in priorities or ["hygiene", "taste", "value"]:
        items += _BY_ASPECT.get(a, [])
    if diet == "jain":
        items += ["Ask whether Jain food is cooked separately (separate vessels, no onion/garlic/root veg)",
                  "Ask how early Jain meals must be requested"]
    if place.type in ("mess", "tiffin"):
        items += ["Ask for the weekly menu and Sunday/holiday timings",
                  "Ask about refunds or pausing the plan during exams/holidays",
                  "Ask whether a trial week or per-meal trial is possible"]
    items.append("Talk to 1-2 current students eating there")
    return Checklist(place_id=place.id, items=list(dict.fromkeys(items)))


class CalendarStub(BaseModel):
    place_id: int
    start: str
    ics: str


def schedule_visit(place: PlaceSummary, when: datetime | None = None, minutes: int = 45) -> CalendarStub:
    """STUB: returns an .ics event. No calendar account is touched."""
    start = when or (datetime.now().replace(hour=19, minute=0, second=0, microsecond=0) + timedelta(days=1))
    end = start + timedelta(minutes=minutes)
    fmt = "%Y%m%dT%H%M%S"
    ics = "\r\n".join([
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//food-finder//EN", "BEGIN:VEVENT",
        f"UID:visit-{place.id}-{start.strftime(fmt)}@food-finder", f"DTSTART:{start.strftime(fmt)}",
        f"DTEND:{end.strftime(fmt)}", f"SUMMARY:Visit {place.name}", f"LOCATION:{place.area}",
        "END:VEVENT", "END:VCALENDAR",
    ])
    return CalendarStub(place_id=place.id, start=start.isoformat(timespec="minutes"), ics=ics)
