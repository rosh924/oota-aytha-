"""Time parsing and opening-hours logic.

Hours are stored as ``HH:MM`` strings. A window whose ``closes`` is earlier than (or equal
to) ``opens`` crosses midnight, e.g. ``18:00 -> 01:30``.
"""

from __future__ import annotations

import re
from datetime import time

_TIME_RE = re.compile(
    r"^\s*(?P<h>\d{1,2})(?:[:.](?P<m>\d{2}))?(?::\d{2})?\s*(?P<ampm>[ap]\.?\s*m\.?)?\s*$",
    re.IGNORECASE,
)


def parse_time(text: str) -> time:
    """Parse common human time formats: ``21:30``, ``9:30 PM``, ``9 pm``, ``9.30pm``,
    ``12 AM`` (midnight), ``noon``/``midnight``.

    Raises:
        ValueError: if the text is not a recognisable time.
    """
    t = text.strip().lower()
    if t in {"noon", "12 noon"}:
        return time(12, 0)
    if t in {"midnight", "12 midnight"}:
        return time(0, 0)
    m = _TIME_RE.match(t)
    if not m:
        raise ValueError(f"Unrecognised time: {text!r}")
    hour, minute = int(m["h"]), int(m["m"] or 0)
    ampm = (m["ampm"] or "").replace(".", "").replace(" ", "")
    if ampm:
        if not 1 <= hour <= 12:
            raise ValueError(f"Invalid 12-hour time: {text!r}")
        hour = hour % 12 + (12 if ampm == "pm" else 0)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"Out-of-range time: {text!r}")
    return time(hour, minute)


def to_hhmm(t: time) -> str:
    return f"{t.hour:02d}:{t.minute:02d}"


def _minutes(t: time) -> int:
    return t.hour * 60 + t.minute


def is_open_at(opens: str | time, closes: str | time, at: time) -> bool:
    """True if a place with window ``[opens, closes)`` is open at ``at``.

    Handles windows that cross midnight (``closes <= opens``). Equal open/close is treated
    as open 24 hours.
    """
    o = _minutes(parse_time(opens) if isinstance(opens, str) else opens)
    c = _minutes(parse_time(closes) if isinstance(closes, str) else closes)
    a = _minutes(at)
    if o == c:
        return True
    if o < c:
        return o <= a < c
    return a >= o or a < c  # crosses midnight


#: Typical serving windows near campus. A row of opening hours labelled for every meal ("all")
#: counts as serving a meal only if it is open during part of that meal's window, so a canteen
#: open 08:00-18:00 is not a dinner option. (The eval keeps its own copy, so it checks this
#: independently.)
MEAL_WINDOWS: dict[str, tuple[str, str]] = {
    "breakfast": ("07:00", "10:30"), "lunch": ("12:00", "15:00"),
    "dinner": ("19:00", "22:30"), "snacks": ("00:00", "23:59"),
}


def _spans(opens: str | time, closes: str | time) -> list[tuple[int, int]]:
    """Minute intervals [start, end) of an opening window, split at midnight."""
    o = _minutes(parse_time(opens) if isinstance(opens, str) else opens)
    c = _minutes(parse_time(closes) if isinstance(closes, str) else closes)
    if o == c:
        return [(0, 24 * 60)]
    return [(o, c)] if o < c else [(o, 24 * 60), (0, c)]


def serves_during(opens: str | time, closes: str | time, meal: str) -> bool:
    """True if the window ``[opens, closes)`` overlaps the serving window of ``meal``
    (a meal without a window, e.g. "all", is served whenever the place is open)."""
    if meal not in MEAL_WINDOWS:
        return True
    w0, w1 = MEAL_WINDOWS[meal]
    lo, hi = _minutes(parse_time(w0)), _minutes(parse_time(w1))
    return any(s < hi and lo < e for s, e in _spans(opens, closes))
