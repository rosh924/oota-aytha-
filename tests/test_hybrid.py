import json

import pytest

from app.config import Settings
from app.data.seed.load import load_seed
from app.retrieval.bm25 import expand_query, tokenize
from app.retrieval.embeddings import FakeEmbedder
from app.retrieval.hybrid import EmbedderMismatchError, HybridRetriever, rrf_fuse
from app.retrieval.indexer import META_FILE, build_index, load_chunks
from app.retrieval.vector_store import QdrantStore


@pytest.fixture
def retriever(conn):
    load_seed(conn)
    store = QdrantStore(":memory:", "t")
    build_index(conn, FakeEmbedder(), store)
    r = HybridRetriever(load_chunks(conn), store, FakeEmbedder())
    yield conn, r
    r.close()


def _ids(conn, *names):
    q = f"SELECT name, id FROM places WHERE name IN ({','.join('?' * len(names))})"
    return dict(conn.execute(q, names).fetchall())


def test_rrf_math_and_ordering():
    fused = rrf_fuse({"a": ["x", "y"], "b": ["y", "z"]}, rrf_k=60)
    scores = {cid: s for cid, s, _ in fused}
    assert scores["y"] == pytest.approx(1 / 62 + 1 / 61)
    assert scores["x"] == pytest.approx(1 / 61)
    assert [cid for cid, _, _ in fused][0] == "y"  # in both lists beats rank 1 in one
    assert fused[1][0] == "x"  # tie x/z broken by best rank
    assert fused[0][2] == {"a": 2, "b": 1}


def test_tokenize_and_synonyms():
    assert tokenize("The dosas were AMAZING!") == ["dosa", "amazing"]
    assert tokenize("glass") == ["glass"]  # no -ss stripping
    assert {"satvik", "onion", "garlic"} <= set(expand_query(["jain"]))


def test_search_respects_place_filter(retriever):
    conn, r = retriever
    ids = list(_ids(conn, "Annapoorna Home Mess", "Late Bite Dosa Camp").values())
    for mode in ("hybrid", "bm25", "dense"):
        hits = r.search("clean kitchen", place_ids=ids, k=20, mode=mode)
        assert hits and {h.place_id for h in hits} <= set(ids)
    assert r.search("anything", place_ids=[]) == []


def test_boost_adds_ranked_list(retriever):
    _, r = retriever
    hits = r.search("food", boost_aspects=["hygiene"], k=10)
    assert any("dense[hygiene]" in h.ranks for h in hits)
    assert all({"bm25", "dense", "dense[hygiene]"} >= h.ranks.keys() for h in hits)


def test_k_per_place_cap(retriever):
    _, r = retriever
    hits = r.search("good food tasty", k=30, k_per_place=2)
    counts = {}
    for h in hits:
        counts[h.place_id] = counts.get(h.place_id, 0) + 1
    assert max(counts.values()) <= 2


def test_search_by_place_covers_every_candidate(retriever):
    conn, r = retriever
    ids = _ids(conn, "Shree Mahaveer Jain Bhojanalaya", "Late Bite Dosa Camp", "Quick Bites Express")
    out = r.search_by_place("is it clean", list(ids.values()), n_per_place=3, doc_types=["review"])
    assert set(out) == set(ids.values())
    assert 1 <= len(out[ids["Late Bite Dosa Camp"]]) <= 3
    assert out[ids["Quick Bites Express"]] == []  # no reviews -> thin-evidence signal


def test_jain_trap_found_by_text_but_not_by_filter(retriever):
    """Retrieval alone WOULD surface the trap place; that's why place search gates it."""
    conn, r = retriever
    hits = r.search("Jain rolls no onion garlic", k=10, mode="bm25")
    trap = _ids(conn, "Midnight Rolls Corner")["Midnight Rolls Corner"]
    assert trap in {h.place_id for h in hits}


def test_from_settings_refuses_embedder_mismatch(conn, tmp_path):
    load_seed(conn)
    (tmp_path / META_FILE).write_text(json.dumps({"embedder": "ollama:nomic-embed-text"}), encoding="utf-8")
    s = Settings(qdrant_path=tmp_path, embed_backend="fake")  # index says ollama
    with pytest.raises(EmbedderMismatchError):
        HybridRetriever.from_settings(conn, s)
