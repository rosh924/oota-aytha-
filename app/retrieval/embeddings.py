"""Embedding backends behind one small protocol.

* ``OllamaEmbedder``   - default; ``nomic-embed-text`` via Ollama's ``/api/embed``.
  nomic models are trained with task prefixes, so documents get ``search_document:``
  and queries ``search_query:``. Skipping them measurably hurts retrieval.
* ``SentenceTransformerEmbedder`` - fallback (bge-small), imported lazily.
* ``FakeEmbedder`` - deterministic hashed bag-of-words; lets tests and CI run with no
  model server while still giving "shared words => similar vectors".
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Protocol

import httpx

from app.config import Settings


class Embedder(Protocol):
    name: str

    @property
    def dim(self) -> int: ...
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


class OllamaEmbedder:
    """Embeddings from a local Ollama server."""

    def __init__(self, model: str, base_url: str, batch_size: int = 32, timeout: float = 120.0):
        self.name = f"ollama:{model}"
        self.model = model
        self.batch_size = batch_size
        self._client = httpx.Client(base_url=base_url, timeout=timeout)
        self._dim: int | None = None
        self._prefix = ("search_document: ", "search_query: ") if "nomic" in model else ("", "")

    def _embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            r = self._client.post("/api/embed", json={"model": self.model,
                                                      "input": texts[i:i + self.batch_size]})
            r.raise_for_status()
            out.extend(r.json()["embeddings"])
        return out

    @property
    def dim(self) -> int:
        if self._dim is None:
            self._dim = len(self._embed(["dimension probe"])[0])
        return self._dim

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed([self._prefix[0] + t for t in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._embed([self._prefix[1] + text])[0]


class SentenceTransformerEmbedder:
    """CPU fallback using sentence-transformers (install separately)."""

    def __init__(self, model: str):
        from sentence_transformers import SentenceTransformer  # lazy: heavy import

        self.name = f"st:{model}"
        self._m = SentenceTransformer(model)

    @property
    def dim(self) -> int:
        return int(self._m.get_sentence_embedding_dimension())

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._m.encode(texts, normalize_embeddings=True).tolist()

    def embed_query(self, text: str) -> list[float]:
        # bge models recommend this instruction prefix for queries
        return self._m.encode(["Represent this sentence for searching relevant passages: " + text],
                              normalize_embeddings=True)[0].tolist()


class FakeEmbedder:
    """Deterministic hashed bag-of-words vectors (unit length). For tests/offline only."""

    name = "fake"

    def __init__(self, dim: int = 256):
        self._dim = dim

    @property
    def dim(self) -> int:
        return self._dim

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self._dim
        for tok in re.findall(r"[a-z0-9]+", text.lower()):
            h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
            v[h % self._dim] += 1.0 if (h >> 8) & 1 else -1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


def get_embedder(settings: Settings) -> Embedder:
    """Factory driven by ``FF_EMBED_BACKEND``."""
    if settings.embed_backend == "fake":
        return FakeEmbedder()
    if settings.embed_backend == "sentence_transformers":
        return SentenceTransformerEmbedder(settings.st_model)
    return OllamaEmbedder(settings.embed_model, settings.ollama_base_url)
