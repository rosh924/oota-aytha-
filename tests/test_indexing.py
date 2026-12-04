import httpx
import pytest

from app.config import Settings
from app.data.seed.load import load_seed
from app.retrieval.chunking import split_text
from app.retrieval.embeddings import FakeEmbedder, OllamaEmbedder
from app.retrieval.indexer import build_index, load_chunks
from app.retrieval.vector_store import QdrantStore, point_id


@pytest.fixture
def indexed(conn):
    load_seed(conn)
    store = QdrantStore(":memory:", "test")
    stats = build_index(conn, FakeEmbedder(), store)
    yield conn, store, stats
    store.close()


def test_every_chunk_indexed(indexed):
    conn, store, stats = indexed
    assert stats.chunks == store.count() == len(load_chunks(conn))
    n_docs = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    assert stats.documents == n_docs


def test_chunk_has_context_header_and_payload(indexed):
    conn, _, _ = indexed
    c = load_chunks(conn)[0]
    assert c.embed_text.startswith(c.payload["place_name"]) and c.text in c.embed_text
    assert {"cite_id", "place_id", "aspects", "doc_type", "synthetic"} <= c.payload.keys()


def test_filtered_search_respects_place_ids(indexed):
    conn, store, _ = indexed
    ids = [r[0] for r in conn.execute("SELECT id FROM places WHERE type='mess' LIMIT 2")]
    hits = store.search(FakeEmbedder().embed_query("clean kitchen hygiene"), k=10,
                        flt=store.build_filter(place_ids=ids, doc_types=["review"]))
    assert hits and all(h.payload["place_id"] in ids and h.payload["doc_type"] == "review" for h in hits)


def test_aspect_filter(indexed):
    _, store, _ = indexed
    hits = store.search(FakeEmbedder().embed_query("food"), k=20,
                        flt=store.build_filter(aspects=["hygiene"], sentiment=["neg"]))
    assert hits and all("hygiene" in h.payload["aspects"] and h.payload["sentiment"] == "neg" for h in hits)


def test_point_ids_stable():
    assert point_id("R12") == point_id("R12") != point_id("R13")


def test_split_text_packs_sentences():
    text = " ".join(f"Sentence number {i} is here." for i in range(60))
    pieces = split_text(text, max_chars=200)
    assert len(pieces) > 1 and all(len(p) <= 200 for p in pieces)
    assert " ".join(pieces) == text


def _ollama_up() -> bool:
    try:
        return httpx.get(Settings().ollama_base_url + "/api/tags", timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


@pytest.mark.ollama
@pytest.mark.skipif(not _ollama_up(), reason="Ollama not reachable")
def test_ollama_embedder_dim_and_prefix():
    s = Settings()
    e = OllamaEmbedder(s.embed_model, s.ollama_base_url)
    assert e.dim == 768
    q = e.embed_query("clean Jain mess")
    d = e.embed_documents(["clean Jain mess"])[0]
    assert len(q) == len(d) == 768 and q != d  # different task prefixes
