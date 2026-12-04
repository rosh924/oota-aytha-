"""Deterministic aspect + sentiment tagging for review/tip text.

A keyword lexicon is used at ingestion time instead of an LLM because it is fast,
free, reproducible and unit-testable. Tags are stored as Qdrant payload so retrieval can
run a dedicated pass for an aspect the user prioritises (e.g. hygiene) and surface
*negative* evidence that plain similarity search tends to miss. An LLM tagger can be
compared against this baseline in Phase 5.
"""

from __future__ import annotations

import re

from app.core.enums import Aspect, Sentiment

ASPECT_LEXICON: dict[Aspect, tuple[str, ...]] = {
    Aspect.TASTE: (
        "taste", "tasty", "delicious", "flavour", "flavor", "bland", "spicy", "salty",
        "oily", "homely", "home-style", "fresh", "stale", "yummy", "authentic", "sambar",
    ),
    Aspect.HYGIENE: (
        "hygiene", "hygienic", "clean", "dirty", "unclean", "cockroach", "fly", "flies",
        "hair", "stomach ache", "stomach upset", "upset stomach", "food poisoning", "sick",
        "smell", "washroom",
        "kitchen", "filtered water", "ro water", "spotless", "rat",
    ),
    Aspect.PORTION: (
        "portion", "quantity", "filling", "unlimited", "refill", "small plate",
        "not enough", "stomach full", "generous", "less rice", "full meal",
    ),
    Aspect.VALUE: (
        "value", "cheap", "affordable", "expensive", "overpriced", "price", "worth",
        "budget", "pocket", "costly", "hike", "hiked", "rs", "₹",
    ),
    Aspect.SERVICE: (
        "service", "staff", "owner", "aunty", "uncle", "rude", "friendly", "wait",
        "slow", "fast", "delivery", "delivered late", "came late", "on time", "polite",
        "behaviour", "behavior",
    ),
}

_POS = (
    "good", "great", "excellent", "tasty", "delicious", "clean", "hygienic", "friendly",
    "affordable", "worth", "fresh", "love", "best", "generous", "homely", "spotless",
    "recommend", "polite", "nice", "amazing", "satisfying", "fast",
)
_NEG = (
    "stomach issues", "issues", "bad", "worst", "dirty", "unclean", "cockroach", "stale", "rude", "expensive",
    "overpriced", "bland", "sick", "poisoning", "upset", "slow", "hair", "not enough",
    "avoid", "disappoint", "oily", "hike", "hiked", "smell", "never again", "rat",
)


def _contains(text: str, kw: str) -> bool:
    # Word-boundary match for alphabetic keywords; plain substring for symbols like ₹.
    if kw.isascii() and kw[0].isalnum():
        return re.search(rf"(?<![a-z]){re.escape(kw)}(?![a-z])", text) is not None
    return kw in text


def tag_aspects(text: str) -> list[Aspect]:
    """Return aspects mentioned in ``text`` (order follows the Aspect enum)."""
    t = text.lower()
    return [a for a, kws in ASPECT_LEXICON.items() if any(_contains(t, k) for k in kws)]


def aspect_scores(text: str) -> dict[str, int]:
    """Number of lexicon hits per aspect (used to find what a sentence is *mainly* about)."""
    t = text.lower()
    return {a.value: n for a, kws in ASPECT_LEXICON.items() if (n := sum(_contains(t, k) for k in kws))}


_NEGATION = re.compile(r"\b(?:not|never|no|without|nothing|n't)\b(?:\s+\w+){0,3}?\s+$")


def _negated(text: str, kw: str) -> bool:
    """True if every occurrence of ``kw`` is preceded (within 3 words) by a negator,
    e.g. "not oily at all", "never had any stomach issues"."""
    hits = [m.start() for m in re.finditer(rf"(?<![a-z]){re.escape(kw)}(?![a-z])", text)]
    return bool(hits) and all(_NEGATION.search(text[max(0, i - 40):i]) for i in hits)


def tag_sentiment(text: str, rating: float | None = None) -> Sentiment:
    """Coarse sentiment. A star rating, when present, overrides weak lexical signals."""
    if rating is not None:
        if rating >= 4:
            return Sentiment.POS
        if rating <= 2:
            return Sentiment.NEG
    t = text.lower()
    pos = sum(_contains(t, k) and not _negated(t, k) for k in _POS)
    neg = sum(_contains(t, k) and not _negated(t, k) for k in _NEG)
    pos += sum(_contains(t, k) and _negated(t, k) for k in _NEG)  # "not oily" reads as positive
    if pos and neg:
        return Sentiment.MIXED
    if pos:
        return Sentiment.POS
    if neg:
        return Sentiment.NEG
    return Sentiment.MIXED if rating == 3 else Sentiment.NEUTRAL
