"""(Re)build the Qdrant vector index from SQLite.

    python -m scripts.ingest                 # uses FF_EMBED_BACKEND (default: ollama)
    python -m scripts.ingest --backend fake  # no model server needed
"""

from __future__ import annotations

import argparse
import logging

from app.config import get_settings
from app.data.db import connect
from app.retrieval.embeddings import get_embedder
from app.retrieval.indexer import build_index
from app.retrieval.vector_store import QdrantStore


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--backend", choices=["ollama", "sentence_transformers", "fake"])
    ap.add_argument("--demo", action="store_true", help="index the demo dataset (data/demo)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    s = get_settings().demo() if args.demo else get_settings()
    if args.backend:
        s = s.model_copy(update={"embed_backend": args.backend})
    conn = connect(s.db_file)
    store = QdrantStore(s.qdrant_dir, s.qdrant_collection)
    stats = build_index(conn, get_embedder(s), store, meta_dir=s.qdrant_dir,
                        header=s.embed_header)
    print(f"Indexed {stats.chunks} chunks from {stats.documents} documents "
          f"(dim={stats.dim}, embedder={stats.embedder}) in {stats.seconds}s -> {s.qdrant_dir}")
    store.close()
    conn.close()


if __name__ == "__main__":
    main()
