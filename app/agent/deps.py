"""Everything the graph nodes need, injected once (makes nodes testable with fakes)."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

from app.agent.llm import LLM
from app.agent.trace import Tracer
from app.config import Settings
from app.retrieval.hybrid import HybridRetriever


@dataclass
class AgentDeps:
    conn: sqlite3.Connection
    retriever: HybridRetriever
    llm: LLM
    settings: Settings
    tracer: Tracer = field(default_factory=Tracer)
    max_candidates: int = 4          # places shown per sub-task
    evidence_per_place: int = 4
    min_evidence_per_place: int = 2  # fewer than this counts as "thin"
    max_relax: int = 2
    max_reformulate: int = 2
    distance_steps: tuple[float, ...] = (3.0, 5.0)  # km, used by relax_soft
