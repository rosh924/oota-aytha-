"""High-level entry point: ``FoodAgent(...).ask(message, user_id)``."""

from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Callable

from app.agent.deps import AgentDeps
from app.agent.graph import build_graph
from app.agent.llm import LLM, OllamaLLM
from app.agent.state import AgentAnswer
from app.agent.trace import TraceEvent, Tracer
from app.config import PROJECT_ROOT, Settings, get_settings
from app.data.db import connect
from app.retrieval.hybrid import HybridRetriever

log = logging.getLogger(__name__)
TRACE_DIR = PROJECT_ROOT / "logs" / "traces"


class FoodAgent:
    def __init__(self, conn: sqlite3.Connection, retriever: HybridRetriever, llm: LLM,
                 settings: Settings, trace_dir=TRACE_DIR, **deps_kw):
        self.conn, self.retriever, self.llm, self.settings = conn, retriever, llm, settings
        self.trace_dir, self.deps_kw = trace_dir, deps_kw

    @classmethod
    def from_settings(cls, settings: Settings | None = None, threaded: bool = False) -> "FoodAgent":
        """``threaded=True`` lets the connection be used from worker threads (the API holds a
        lock around every use)."""
        s = settings or get_settings()
        conn = connect(s.db_file, check_same_thread=not threaded)
        return cls(conn, HybridRetriever.from_settings(conn, s),
                   OllamaLLM(s.chat_model, s.ollama_base_url), s)

    def ask(self, message: str, user_id: str = "demo",
            on_event: Callable[[TraceEvent], None] | None = None) -> tuple[AgentAnswer, Tracer]:
        """Run the graph once. A fresh Tracer per question = one JSONL trace per question.
        ``on_event`` receives each trace event as it happens (used for streaming)."""
        tracer = Tracer(self.trace_dir, listener=on_event)
        deps = AgentDeps(self.conn, self.retriever, self.llm, self.settings, tracer, **self.deps_kw)
        t0 = time.perf_counter()
        final = build_graph(deps).invoke({"message": message, "user_id": user_id},
                                         {"recursion_limit": 80})
        tracer.log("done", f"total {time.perf_counter() - t0:.1f}s", ms=int((time.perf_counter() - t0) * 1000))
        return final["answer"], tracer

    def close(self) -> None:
        self.retriever.close()
        self.conn.close()
