"""Build the Qdrant index from SQLite (the source of truth).

The index is always rebuilt in full: the corpus is small (hundreds of chunks), a full
rebuild takes seconds, and it removes any chance of the vector store drifting out of sync
with the DB. Incremental upserts are possible later because point IDs are stable.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from app.data.repository import iter_documents
from app.retrieval.chunking import Chunk, chunks_from_row
from app.retrieval.embeddings import Embedder
from app.retrieval.vector_store import QdrantStore

log = logging.getLogger(__name__)


@dataclass
class IndexStats:
    documents: int
    chunks: int
    dim: int
    embedder: str
    seconds: float
    header: bool = False


def load_chunks(conn: sqlite3.Connection, module: str | None = None) -> list[Chunk]:
    """All chunks for the corpus. Also used by the BM25 index (Phase 2) so both indexes
    see exactly the same units."""
    return [c for row in iter_documents(conn, module) for c in chunks_from_row(row)]


META_FILE = "index_meta.json"


def read_meta(store_dir: Path) -> dict | None:
    """Metadata of the last build (embedder name, dim...), or None if never built."""
    f = Path(store_dir) / META_FILE
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def build_index(
    conn: sqlite3.Connection, embedder: Embedder, store: QdrantStore, meta_dir: Path | None = None,
    header: bool = False,
) -> IndexStats:
    """Chunk every document, embed, and (re)create the collection.

    If ``meta_dir`` is given, the embedder name/dim are written there so query-time code
    can refuse to search with a different embedder than the one that built the index.
    """
    t0 = time.perf_counter()
    chunks = load_chunks(conn)
    n_docs = len({c.doc_id for c in chunks})
    store.recreate(embedder.dim)
    vectors = embedder.embed_documents([c.embed_text if header else c.text for c in chunks])
    store.upsert(chunks, vectors)
    stats = IndexStats(n_docs, len(chunks), embedder.dim, embedder.name,
                       round(time.perf_counter() - t0, 2), header)
    if meta_dir is not None:
        (Path(meta_dir) / META_FILE).write_text(json.dumps(asdict(stats), indent=1), encoding="utf-8")
    log.info("indexed %s", stats)
    return stats
