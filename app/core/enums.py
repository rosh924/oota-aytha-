"""Shared enumerations (string-valued so they serialise cleanly to SQLite / JSON / Qdrant)."""

from __future__ import annotations

from enum import StrEnum


class PlaceType(StrEnum):
    RESTAURANT = "restaurant"
    MESS = "mess"
    TIFFIN = "tiffin"
    CANTEEN = "canteen"
    CAFE = "cafe"


class DietTag(StrEnum):
    """Place-level diet capabilities. A place can have several.

    ``JAIN_AVAILABLE`` is stricter than veg (no onion, garlic or root vegetables), so a
    Jain request must match this tag, never just ``VEG_ONLY``.
    """

    VEG_ONLY = "veg_only"
    JAIN_AVAILABLE = "jain_available"
    SATVIK = "satvik"
    EGG = "egg"
    NON_VEG = "non_veg"


class ItemDiet(StrEnum):
    """Diet of a single menu item / meal plan."""

    VEG = "veg"
    JAIN = "jain"
    EGG = "egg"
    NON_VEG = "non_veg"


class Meal(StrEnum):
    BREAKFAST = "breakfast"
    LUNCH = "lunch"
    DINNER = "dinner"
    SNACKS = "snacks"
    ALL = "all"


class DietReq(StrEnum):
    """What a user *can* eat (a hard constraint), as opposed to what a place offers.

    * ``jain``      - needs a place tagged ``jain_available``
    * ``pure_veg``  - needs a ``veg_only`` kitchen (some vegetarians won't eat where meat is cooked)
    * ``veg``       - needs vegetarian food to be available (mixed kitchens are fine)
    * ``egg``       - eggetarian: vegetarian or egg food available
    * ``any``       - no diet restriction (non-vegetarian users)
    """

    ANY = "any"
    EGG = "egg"
    VEG = "veg"
    PURE_VEG = "pure_veg"
    JAIN = "jain"


#: Menu-item diets a user with a given requirement can eat.
COMPATIBLE_ITEM_DIETS: dict[DietReq, frozenset[str]] = {
    DietReq.JAIN: frozenset({"jain"}),
    DietReq.PURE_VEG: frozenset({"veg", "jain"}),
    DietReq.VEG: frozenset({"veg", "jain"}),
    DietReq.EGG: frozenset({"veg", "jain", "egg"}),
    DietReq.ANY: frozenset({"veg", "jain", "egg", "non_veg"}),
}


class DocType(StrEnum):
    REVIEW = "review"
    TIP = "tip"
    MENU_TEXT = "menu_text"


class Aspect(StrEnum):
    TASTE = "taste"
    HYGIENE = "hygiene"
    PORTION = "portion"
    VALUE = "value"
    SERVICE = "service"


class Sentiment(StrEnum):
    POS = "pos"
    NEG = "neg"
    MIXED = "mixed"
    NEUTRAL = "neutral"


class AuthorKind(StrEnum):
    STUDENT = "student"
    SENIOR = "senior"
    OWNER = "owner"
    OSM = "osm"            # factual listing data from OpenStreetMap, not an opinion


class Source(StrEnum):
    SEED = "seed"
    GFORM = "gform"
    MANUAL = "manual"
    OSM = "osm"            # OpenStreetMap (ODbL): real places, no prices or reviews


#: Prefix used for stable citation IDs per document type.
CITE_PREFIX: dict[DocType, str] = {
    DocType.REVIEW: "R",
    DocType.TIP: "T",
    DocType.MENU_TEXT: "M",
}
