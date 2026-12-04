"""Application service behind the API: one agent, one lock.

The agent shares one SQLite connection and one embedded Qdrant client, and there is one local
LLM that answers one prompt at a time anyway, so requests are serialised with a lock. That is
the honest throughput of a single-GPU Ollama setup. Scaling out would need a server-mode
Qdrant, a connection per request and a queue in front of the model.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable

import httpx

from app.agent.runner import FoodAgent
from app.agent.state import AgentAnswer
from app.agent.trace import TraceEvent, Tracer
from app.api.schemas import Health, MenuSaved, MenuSubmission
from app.core.enums import DocType
from app.core.models import DocumentIn
from app.core.schemas import PlaceFilters, PlaceSearchResult
from app.data.db import transaction
from app.data.importers.menu_ocr import ocr_available
from app.data.repository import add_document, add_menu_items, iter_documents, place_detail
from app.memory.profile import UserProfile, get_profile, reset_profile
from app.retrieval.chunking import chunks_from_row
from app.retrieval.indexer import read_meta
from app.retrieval.place_search import search_places


class FoodService:
    def __init__(self, agent: FoodAgent):
        self.agent = agent
        self.settings = agent.settings
        self._lock = threading.Lock()

    @classmethod
    def from_settings(cls) -> "FoodService":
        return cls(FoodAgent.from_settings(threaded=True))

    @property
    def conn(self) -> sqlite3.Connection:
        return self.agent.conn

    def busy(self) -> bool:
        return self._lock.locked()

    # ---- agent ----------------------------------------------------------------------
    def ask(self, message: str, user_id: str,
            on_event: Callable[[TraceEvent], None] | None = None) -> tuple[AgentAnswer, Tracer]:
        with self._lock:
            return self.agent.ask(message, user_id, on_event=on_event)

    # ---- facts ----------------------------------------------------------------------
    def search(self, filters: PlaceFilters) -> PlaceSearchResult:
        with self._lock:
            return search_places(self.conn, filters)

    def place(self, place_id: int) -> dict | None:
        with self._lock:
            return place_detail(self.conn, place_id)

    def campuses(self) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self.conn.execute("SELECT id, name, lat, lon FROM campuses ORDER BY id")]

    # ---- memory ---------------------------------------------------------------------
    def profile(self, user_id: str) -> UserProfile:
        with self._lock:
            return get_profile(self.conn, user_id)

    def reset_profile(self, user_id: str) -> None:
        with self._lock:
            reset_profile(self.conn, user_id)

    # ---- contributions --------------------------------------------------------------
    def add_menu(self, place_id: int, sub: MenuSubmission) -> MenuSaved:
        """Store a reviewed menu (SQLite first, the source of truth), then index it so the agent
        can cite it right away. Raises ``KeyError`` for an unknown place."""
        with self._lock:
            with transaction(self.conn):
                cite = add_document(self.conn, place_id, DocumentIn(doc_type=DocType.MENU_TEXT, text=sub.text))
                n_items = add_menu_items(self.conn, place_id, sub.items)
            row = next(r for r in iter_documents(self.conn) if r["cite_id"] == cite)
            n_chunks = self.agent.retriever.add_chunks(chunks_from_row(row), header=self.settings.embed_header)
        return MenuSaved(cite_id=cite, items_added=n_items, chunks_indexed=n_chunks)

    # ---- ops ------------------------------------------------------------------------
    def health(self) -> Health:
        ollama, model_ok = False, False
        try:
            r = httpx.get(f"{self.settings.ollama_base_url}/api/tags", timeout=2)
            names = {m.get("name", "") for m in r.json().get("models", [])}
            ollama = r.status_code == 200
            model_ok = any(n == self.settings.chat_model or n.startswith(self.settings.chat_model + ":")
                           for n in names)
        except (httpx.HTTPError, ValueError):
            pass
        with self._lock:
            one = lambda sql: self.conn.execute(sql).fetchone()[0]  # noqa: E731
            places, synth, docs = (one("SELECT COUNT(*) FROM places"),
                                   one("SELECT COUNT(*) FROM places WHERE synthetic=1"),
                                   one("SELECT COUNT(*) FROM documents"))
        return Health(status="ok" if ollama and model_ok else "degraded", chat_model=self.settings.chat_model,
                      ollama=ollama, model_available=model_ok, places=places, synthetic_places=synth,
                      documents=docs, index=read_meta(self.settings.qdrant_dir), ocr_available=ocr_available())

    def close(self) -> None:
        self.agent.close()
