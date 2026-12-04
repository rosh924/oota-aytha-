"""Retrieval benchmark: BM25 vs dense vs hybrid (+ ablations) on the synthetic corpus.

    python -m eval.retrieval_bench            # writes eval/retrieval_bench.md

Ground truth comes from the generator, not from a model: every synthetic review/tip is
assembled from template snippets, so "which chunks talk about getting sick" is known
exactly. Queries are deliberately *paraphrased* (they avoid the template wording) so
lexical overlap alone does not win.

Variants: bm25 (with/without synonym expansion), dense (with/without contextual header),
hybrid (RRF of bm25 + dense). Corpus-wide search, no place filter.
"""

from __future__ import annotations

import logging
import math
import time
from pathlib import Path

from app.config import get_settings
from app.data.db import connect
from app.data.seed import templates as T
from app.retrieval.chunking import Chunk
from app.retrieval.embeddings import get_embedder
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.indexer import load_chunks
from app.retrieval.vector_store import QdrantStore

OUT = Path(__file__).with_name("retrieval_bench.md")
K = 10

S = T.ASPECT_SNIPPETS
QUERIES: list[tuple[str, list[str]]] = [
    ("did anyone get sick or find insects in the food", S["hygiene"]["bad"]),
    ("spotless kitchen with purified drinking water", S["hygiene"]["good"]),
    ("food that tastes like home cooking", S["taste"]["good"]),
    ("food was stale or greasy", S["taste"]["bad"]),
    ("staff misbehaved or made us wait forever", S["service"]["bad"]),
    ("they increased the prices recently", [S["value"]["bad"][1], "hiked the monthly mess price"]),
    ("Jain meals without onion and garlic", T.JAIN_SNIPPETS + T.TIPS_JAIN + ["Jain rolls on request"]),
    ("somewhere to eat after the library closes at night", T.LATE_NIGHT_SNIPPETS + T.TIPS_LATE),
    ("lunch box brought to my PG", T.TIFFIN_SNIPPETS),
    ("is a monthly mess subscription worth the money", T.MESS_SNIPPETS),
    ("big servings and I can get extra rice", S["portion"]["good"]),
    ("the plate was too small to fill me up", S["portion"]["bad"]),
    ("cheap food that fits a student budget", S["value"]["good"]),
]


def fragment(template: str) -> str:
    """Longest literal piece of a template (templates may contain '{dish}')."""
    return max(template.split("{dish}"), key=len).strip(" .,")


def relevant_ids(chunks: list[Chunk], templates: list[str]) -> set[str]:
    frags = [fragment(t).lower() for t in templates]
    return {c.chunk_id for c in chunks
            if c.payload["doc_type"] != "menu_text" and any(f in c.text.lower() for f in frags)}


def metrics(ranked: list[str], rel: set[str]) -> dict[str, float]:
    top = ranked[:K]
    hits = [1 if cid in rel else 0 for cid in top]
    dcg = sum(h / math.log2(i + 2) for i, h in enumerate(hits))
    idcg = sum(1 / math.log2(i + 2) for i in range(min(len(rel), K)))
    rr = next((1 / (i + 1) for i, h in enumerate(hits) if h), 0.0)
    return {"P@10": sum(hits) / K, "R@10": sum(hits) / len(rel), "MRR": rr,
            "nDCG@10": dcg / idcg if idcg else 0.0}


def main() -> None:
    logging.getLogger("httpx").setLevel(logging.WARNING)
    s = get_settings().demo()  # labelled synthetic corpus; the live DB holds OpenStreetMap places
    conn = connect(s.db_file)
    chunks = load_chunks(conn)
    embedder = get_embedder(s)
    t0 = time.perf_counter()
    stores = {}
    for name, use_header in (("raw", False), ("header", True)):
        st = QdrantStore(":memory:", name)
        st.recreate(embedder.dim)
        st.upsert(chunks, embedder.embed_documents([c.embed_text if use_header else c.text for c in chunks]))
        stores[name] = st
    print(f"built raw + header indexes in {time.perf_counter() - t0:.1f}s")
    raw = HybridRetriever(chunks, stores["raw"], embedder)
    hdr = HybridRetriever(chunks, stores["header"], embedder, bm25_header=True)
    nosyn = HybridRetriever(chunks, None, None, use_synonyms=False)

    variants = {
        "bm25 (no synonyms)": lambda q: nosyn.search(q, k=K, mode="bm25"),
        "bm25 (+synonyms)": lambda q: raw.search(q, k=K, mode="bm25"),
        "bm25 (+synonyms, +header)": lambda q: hdr.search(q, k=K, mode="bm25"),
        "dense (raw text)": lambda q: raw.search(q, k=K, mode="dense"),
        "dense (+header)": lambda q: hdr.search(q, k=K, mode="dense"),
        "hybrid RRF (+header)": lambda q: hdr.search(q, k=K, mode="hybrid"),
        "hybrid RRF (raw text) [default]": lambda q: raw.search(q, k=K, mode="hybrid"),
    }
    names = list(variants)
    per_query: list[tuple[str, int, dict[str, float]]] = []
    totals = {v: {m: 0.0 for m in ("P@10", "R@10", "MRR", "nDCG@10")} for v in names}
    for q, templates in QUERIES:
        rel = relevant_ids(chunks, templates)
        assert rel, f"no relevant chunks for {q!r}"
        row = {}
        for v in names:
            m = metrics([h.chunk_id for h in variants[v](q)], rel)
            for key, val in m.items():
                totals[v][key] += val
            row[v] = m["nDCG@10"]
        per_query.append((q, len(rel), row))
    n = len(QUERIES)

    lines = ["# Retrieval benchmark (synthetic corpus)", "",
             f"{len(chunks)} chunks, {n} paraphrased queries, embedder `{embedder.name}`, k={K}. "
             "Relevance = chunk contains a generator template snippet for the queried concept "
             "(objective labels, no LLM judge). Corpus-wide search (no place filter).", "",
             "## Mean over queries", "", "| variant | P@10 | R@10 | MRR | nDCG@10 |", "|---|---|---|---|---|"]
    for v in names:
        t = totals[v]
        lines.append(f"| {v} | {t['P@10']/n:.3f} | {t['R@10']/n:.3f} | {t['MRR']/n:.3f} | {t['nDCG@10']/n:.3f} |")
    lines += ["", "## nDCG@10 per query", "",
              "| query | #rel | " + " | ".join(names) + " |", "|---|---|" + "---|" * len(names)]
    for q, nrel, row in per_query:
        best = max(row.values())
        cells = [f"**{row[v]:.2f}**" if row[v] == best else f"{row[v]:.2f}" for v in names]
        lines.append(f"| {q} | {nrel} | " + " | ".join(cells) + " |")
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[6:6 + 2 + len(names)]))
    print(f"\nwrote {OUT}")
    for st in stores.values():
        st.close()
    conn.close()


if __name__ == "__main__":
    main()
