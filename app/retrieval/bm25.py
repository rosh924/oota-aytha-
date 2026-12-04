"""In-memory BM25 over the same chunks that are in Qdrant.

BM25 catches exact words that embeddings blur: dish names ("pulao"), "Jain", "RO water",
"Rs 20". It is rebuilt from SQLite at startup (milliseconds for hundreds of chunks), so
there is no second store to keep in sync.

Query-side synonym expansion bridges student vocabulary ("satvik", "no onion garlic",
"dabba") to review vocabulary. It is applied to BM25 only; embeddings already handle
paraphrase.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from rank_bm25 import BM25Okapi

from app.retrieval.chunking import Chunk

STOPWORDS = frozenset(
    "a an and are as at be but by for from has have i in is it its me my of on or so that the "
    "their there they this to was were what when where which who will with you your any can do "
    "does get got here how if just near nearby some place places".split()
)

#: token -> extra tokens added to the query (BM25 only).
SYNONYMS: dict[str, tuple[str, ...]] = {
    "jain": ("satvik", "onion", "garlic"),
    "satvik": ("jain", "onion", "garlic"),
    "hygiene": ("clean", "hygienic", "dirty", "kitchen", "cockroach"),
    "hygienic": ("clean", "hygiene", "kitchen"),
    "clean": ("hygiene", "hygienic", "spotless"),
    "sick": ("stomach", "upset", "poisoning"),
    "cheap": ("affordable", "budget", "value"),
    "affordable": ("cheap", "budget", "value"),
    "late": ("night", "midnight"),
    "night": ("late", "midnight"),
    "tiffin": ("dabba", "delivered", "delivery"),
    "dabba": ("tiffin", "delivered"),
    "mess": ("plan", "monthly"),
    "monthly": ("plan", "mess"),
    "rude": ("staff", "behaviour"),
    "quantity": ("portion", "filling"),
    "portion": ("quantity", "filling"),
}

_TOKEN = re.compile(r"[a-z0-9₹]+")


def tokenize(text: str) -> list[str]:
    """Lowercase word tokens, stopwords removed, naive plural folding (dosas -> dosa)."""
    toks = []
    for t in _TOKEN.findall(text.lower()):
        if t in STOPWORDS:
            continue
        if len(t) > 4 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]
        toks.append(t)
    return toks


def expand_query(tokens: list[str]) -> list[str]:
    out = list(tokens)
    for t in tokens:
        out.extend(s for s in SYNONYMS.get(t, ()) if s not in out)
    return out


class BM25Index:
    def __init__(self, chunks: list[Chunk], use_synonyms: bool = True, use_header: bool = False):
        """Index raw chunk text (default) or ``embed_text`` (text + contextual header)."""
        self.chunks = chunks
        self.use_synonyms = use_synonyms
        docs = [tokenize(c.embed_text if use_header else c.text) for c in chunks]
        self._bm25 = BM25Okapi(docs) if chunks else None

    def search(
        self, query: str, k: int = 50, allow: Callable[[Chunk], bool] | None = None
    ) -> list[tuple[Chunk, float]]:
        """Top-``k`` chunks with a positive score, optionally restricted by ``allow``."""
        if self._bm25 is None:
            return []
        q = tokenize(query)
        if self.use_synonyms:
            q = expand_query(q)
        if not q:
            return []
        scores = self._bm25.get_scores(q)
        ranked = sorted(
            ((c, float(s)) for c, s in zip(self.chunks, scores)
             if s > 0 and (allow is None or allow(c))),
            key=lambda x: x[1], reverse=True,
        )
        return ranked[:k]
