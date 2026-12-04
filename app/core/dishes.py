"""Dish / cuisine words: what a student asks for ("biryani", "dosa") and how a place shows it.

This is a *soft* preference, never a hard constraint. ``search_places`` uses it to rank places
whose name, menu, reviews or OpenStreetMap cuisine listing mention the dish ahead of nearer places
that don't; nothing is excluded. The same pattern is used on both sides (message and place text),
so "biriyani" in a question matches "biryani" in an OSM ``cuisine=biryani`` listing.
"""

from __future__ import annotations

import re

#: canonical term -> pattern (matched case-insensitively on word boundaries).
DISHES: dict[str, str] = {
    "biryani": r"biry?ani|biriyani|briyani",
    "dosa": r"dosas?|idli|vada|uttapam",
    "south indian": r"south[\s_-]?indian|udupi|darshini",
    "north indian": r"north[\s_-]?indian|punjabi|naan|paneer|tandoori",
    "chinese": r"chinese|noodles|fried rice|manchurian|indo[\s_-]?chinese",
    "momos": r"momos?",
    "pizza": r"pizzas?",
    "burger": r"burgers?",
    "shawarma": r"shawarma|kathi|rolls?|wraps?",
    "arabian": r"arabian|mandi|lebanese",
    "kerala": r"kerala|malabar|appam|parotta|porotta|malayali",
    "andhra": r"andhra|chettinad|telugu",
    "coffee": r"coffee|espresso|filter kaapi",
    "tea": r"chai|tea",
    "bakery": r"bakery|bakes?|cakes?|pastry|pastries|puffs?",
    "ice cream": r"ice[\s_-]?creams?|gelato|desserts?",
    "juice": r"juices?|shakes?|smoothies?",
    "sandwich": r"sandwich(?:es)?",
    "thali": r"thalis?",
    "chicken": r"chicken|kebabs?|grill",
    "seafood": r"seafood|fish|prawns?",
}
#: Places that list a broader cuisine usually serve the asked dish ("dosa" -> a South Indian / Udupi
#: place). Used only to *rank*; the card shows the term the place really mentions, never the asked one.
RELATED: dict[str, list[str]] = {"dosa": ["south indian"], "momos": ["chinese"], "shawarma": ["arabian"],
                                 "thali": ["south indian", "north indian"]}


def expand(terms: list[str]) -> list[str]:
    """Asked terms first, then related cuisines (deduplicated)."""
    return list(dict.fromkeys([*terms, *(r for t in terms for r in RELATED.get(t, []))]))


_RE = {k: re.compile(rf"\b(?:{p})\b", re.I) for k, p in DISHES.items()}


def extract_dishes(text: str) -> list[str]:
    """Canonical dish terms mentioned in a message, in vocabulary order."""
    return [k for k, rx in _RE.items() if rx.search(text or "")]


def dishes_in(text: str, terms: list[str]) -> list[str]:
    """Which of ``terms`` the place text mentions."""
    return [t for t in terms if t in _RE and _RE[t].search(text or "")]
