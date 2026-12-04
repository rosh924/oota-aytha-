"""Thin wrapper over Qdrant in local (embedded, on-disk) mode.

Local mode needs no Docker/server, but only one process may open the folder at a time.
The API server will own the store; the Streamlit UI talks to the API rather than
opening Qdrant itself (Phase 4).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.http import models as qm

from app.retrieval.chunking import Chunk

_NS = uuid.UUID("6f1c3a52-9a0e-4c43-9d3b-5a1f0f0d7e11")


def point_id(chunk_id: str) -> str:
    """Stable UUID for a chunk, so re-indexing overwrites instead of duplicating."""
    return str(uuid.uuid5(_NS, chunk_id))


@dataclass
class Hit:
    chunk_id: str
    score: float
    payload: dict[str, Any]


class QdrantStore:
    def __init__(self, path: Path | str, collection: str):
        """``path=":memory:"`` gives an ephemeral store (tests)."""
        self.collection = collection
        if str(path) == ":memory:":
            self.client = QdrantClient(location=":memory:")
        else:
            Path(path).mkdir(parents=True, exist_ok=True)
            self.client = QdrantClient(path=str(path))

    def recreate(self, dim: int) -> None:
        """Drop and create the collection (cosine distance)."""
        if self.client.collection_exists(self.collection):
            self.client.delete_collection(self.collection)
        self.client.create_collection(
            self.collection, vectors_config=qm.VectorParams(size=dim, distance=qm.Distance.COSINE)
        )

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]], batch: int = 128) -> None:
        for i in range(0, len(chunks), batch):
            self.client.upsert(self.collection, points=[
                qm.PointStruct(id=point_id(c.chunk_id), vector=v, payload=c.payload)
                for c, v in zip(chunks[i:i + batch], vectors[i:i + batch])
            ])

    def count(self) -> int:
        return self.client.count(self.collection, exact=True).count

    @staticmethod
    def build_filter(
        place_ids: list[int] | None = None, doc_types: list[str] | None = None,
        aspects: list[str] | None = None, module: str | None = None,
        sentiment: list[str] | None = None,
    ) -> qm.Filter | None:
        """AND of the given conditions; each list is an OR (``MatchAny``)."""
        must: list[qm.Condition] = []
        for key, vals in (("place_id", place_ids), ("doc_type", doc_types),
                          ("aspects", aspects), ("sentiment", sentiment)):
            if vals:
                must.append(qm.FieldCondition(key=key, match=qm.MatchAny(any=list(vals))))
        if module:
            must.append(qm.FieldCondition(key="module", match=qm.MatchValue(value=module)))
        return qm.Filter(must=must) if must else None

    def search(self, vector: list[float], k: int = 10, flt: qm.Filter | None = None) -> list[Hit]:
        res = self.client.query_points(self.collection, query=vector, limit=k,
                                       query_filter=flt, with_payload=True)
        return [Hit(p.payload["chunk_id"], p.score, p.payload) for p in res.points]

    def close(self) -> None:
        self.client.close()
