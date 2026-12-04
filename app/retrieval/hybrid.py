"""Hybrid retrieval: BM25 + dense vectors, fused with Reciprocal Rank Fusion.

    rrf(d) = sum over ranked lists L of 1 / (rrf_k + rank_L(d))

Why RRF: BM25 scores are unbounded and corpus-dependent, while cosine scores from
nomic-embed-text are compressed into a narrow band (about 0.65-0.72 here). Adding or
weighting the raw scores would need per-corpus calibration; ranks need none. ``rrf_k=60``
is the standard constant from Cormack et al. (2009).

Aspect boost: when the user prioritises e.g. hygiene, one extra ranked list is added,
restricted to chunks tagged with that aspect. That surfaces *negative* hygiene reviews
that a similarity search for "clean, hygienic" tends to rank low.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Literal

from app.config import Settings
from app.retrieval.bm25 import BM25Index
from app.retrieval.chunking import Chunk
from app.retrieval.embeddings import Embedder, get_embedder
from app.retrieval.indexer import load_chunks, read_meta
from app.retrieval.vector_store import QdrantStore

Mode = Literal["hybrid", "bm25", "dense"]


@dataclass
class RetrievedChunk:
    chunk_id: str
    place_id: int
    text: str
    payload: dict[str, Any]
    score: float                                         # fused RRF score
    ranks: dict[str, int] = field(default_factory=dict)  # list name -> 1-based rank


class EmbedderMismatchError(RuntimeError):
    pass


def rrf_fuse(ranked_lists: dict[str, list[str]], rrf_k: int = 60) -> list[tuple[str, float, dict[str, int]]]:
    """Fuse ranked ID lists. Returns ``(id, score, {list: rank})`` sorted by score desc.

    Ties are broken by best single rank, then by ID, so output is deterministic.
    """
    scores: dict[str, float] = defaultdict(float)
    ranks: dict[str, dict[str, int]] = defaultdict(dict)
    for name, ids in ranked_lists.items():
        for r, cid in enumerate(ids, start=1):
            scores[cid] += 1.0 / (rrf_k + r)
            ranks[cid][name] = r
    return sorted(((cid, s, ranks[cid]) for cid, s in scores.items()),
                  key=lambda x: (-x[1], min(x[2].values()), x[0]))


class HybridRetriever:
    def __init__(self, chunks: list[Chunk], store: QdrantStore | None, embedder: Embedder | None,
                 rrf_k: int = 60, pool: int = 50, use_synonyms: bool = True,
                 bm25_header: bool = False):
        self.chunks = {c.chunk_id: c for c in chunks}
        self._bm25_kw = {"use_synonyms": use_synonyms, "use_header": bm25_header}
        self.bm25 = BM25Index(chunks, **self._bm25_kw)
        self.store, self.embedder = store, embedder
        self.rrf_k, self.pool = rrf_k, pool

    @classmethod
    def from_settings(cls, conn: sqlite3.Connection, s: Settings, **kw: Any) -> "HybridRetriever":
        """Build from the on-disk index, refusing to query with a different embedder than
        the one that built it (vectors from different models are not comparable)."""
        meta = read_meta(s.qdrant_dir)
        if meta is None:
            raise FileNotFoundError("No vector index found. Run: python -m scripts.ingest")
        if meta["embedder"] == "fake":
            s = s.model_copy(update={"embed_backend": "fake"})
        embedder = get_embedder(s)
        if embedder.name != meta["embedder"]:
            raise EmbedderMismatchError(
                f"Index built with {meta['embedder']} but configured embedder is {embedder.name}. "
                "Re-run python -m scripts.ingest.")
        return cls(load_chunks(conn), QdrantStore(s.qdrant_dir, s.qdrant_collection), embedder, **kw)

    def add_chunks(self, chunks: list[Chunk], header: bool = False) -> int:
        """Index new chunks: upsert vectors into Qdrant and rebuild BM25 (cheap at this corpus
        size; BM25 statistics depend on the whole corpus, so it cannot be appended to)."""
        if not chunks:
            return 0
        if self.store is not None and self.embedder is not None:
            vecs = self.embedder.embed_documents([c.embed_text if header else c.text for c in chunks])
            self.store.upsert(chunks, vecs)
        self.chunks.update({c.chunk_id: c for c in chunks})
        self.bm25 = BM25Index(list(self.chunks.values()), **self._bm25_kw)
        return len(chunks)

    # ---- single-list retrievers -------------------------------------------------------
    def _allow(self, place_ids, doc_types, aspects):
        pids = set(place_ids) if place_ids is not None else None
        def ok(c: Chunk) -> bool:
            p = c.payload
            return ((pids is None or p["place_id"] in pids)
                    and (not doc_types or p["doc_type"] in doc_types)
                    and (not aspects or bool(set(aspects) & set(p["aspects"]))))
        return ok

    def _bm25(self, query, place_ids, doc_types, aspects) -> list[str]:
        return [c.chunk_id for c, _ in self.bm25.search(
            query, self.pool, self._allow(place_ids, doc_types, aspects))]

    def _dense(self, qvec, place_ids, doc_types, aspects) -> list[str]:
        if self.store is None or qvec is None:
            return []
        flt = self.store.build_filter(place_ids=place_ids, doc_types=doc_types, aspects=aspects)
        return [h.chunk_id for h in self.store.search(qvec, self.pool, flt)]

    # ---- public API -------------------------------------------------------------------
    def search(
        self, query: str, *, place_ids: list[int] | None = None, doc_types: list[str] | None = None,
        aspects: list[str] | None = None, boost_aspects: list[str] | None = None, k: int = 10,
        k_per_place: int | None = None, mode: Mode = "hybrid",
    ) -> list[RetrievedChunk]:
        """Retrieve evidence chunks.

        Args:
            place_ids: restrict to these places (output of place search). ``[]`` returns nothing.
            doc_types / aspects: hard payload filters.
            boost_aspects: add one aspect-restricted dense ranked list per aspect (hybrid/dense).
            k_per_place: cap chunks per place so one heavily-reviewed place can't crowd out others.
        """
        if place_ids is not None and not place_ids:
            return []
        lists: dict[str, list[str]] = {}
        qvec = self.embedder.embed_query(query) if (mode != "bm25" and self.embedder) else None
        if mode in ("hybrid", "bm25"):
            lists["bm25"] = self._bm25(query, place_ids, doc_types, aspects)
        if mode in ("hybrid", "dense"):
            lists["dense"] = self._dense(qvec, place_ids, doc_types, aspects)
            for a in boost_aspects or []:
                lists[f"dense[{a}]"] = self._dense(qvec, place_ids, doc_types, [a])

        out: list[RetrievedChunk] = []
        per_place: dict[int, int] = defaultdict(int)
        for cid, score, ranks in rrf_fuse(lists, self.rrf_k):
            c = self.chunks.get(cid)
            if c is None:  # index and DB out of sync; skip rather than cite a ghost
                continue
            if k_per_place is not None and per_place[c.place_id] >= k_per_place:
                continue
            per_place[c.place_id] += 1
            out.append(RetrievedChunk(cid, c.place_id, c.text, c.payload, round(score, 5), ranks))
            if len(out) >= k:
                break
        return out

    def search_by_place(
        self, query: str, place_ids: list[int], n_per_place: int = 4, **kw: Any
    ) -> dict[int, list[RetrievedChunk]]:
        """Top ``n_per_place`` chunks for *each* candidate place (one fused ranking, then
        grouped). Used by the agent so every candidate gets evidence, not just the place
        with the most matching reviews. Places with no matching text map to ``[]``, which
        is the "thin evidence" signal for self-correction.
        """
        old_pool = self.pool
        self.pool = max(self.pool, 2 * n_per_place * len(place_ids))
        try:
            hits = self.search(query, place_ids=place_ids, k=n_per_place * len(place_ids),
                               k_per_place=n_per_place, **kw)
        finally:
            self.pool = old_pool
        out: dict[int, list[RetrievedChunk]] = {pid: [] for pid in place_ids}
        for h in hits:
            out[h.place_id].append(h)
        return out

    def close(self) -> None:
        if self.store is not None:
            self.store.close()
