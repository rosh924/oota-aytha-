"""Step-by-step agent trace (for demos, debugging and eval).

Every node and tool call appends one event: what ran, a one-line reasoning summary, the
inputs/outputs (summarised) and latency. Events are kept in memory and written as JSONL
to ``logs/traces/<session>.jsonl``.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from pydantic import BaseModel, Field

log = logging.getLogger("agent.trace")


class TraceEvent(BaseModel):
    ts: str
    step: int
    node: str
    kind: str = "node"          # node | tool | llm | decision
    summary: str = ""           # human-readable reasoning summary
    data: dict[str, Any] = Field(default_factory=dict)
    ms: int = 0


class Tracer:
    def __init__(self, out_dir: Path | None = None, session_id: str | None = None,
                 listener: "Callable[[TraceEvent], None] | None" = None):
        self.session_id = session_id or datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        self.events: list[TraceEvent] = []
        self.path = (out_dir / f"{self.session_id}.jsonl") if out_dir else None
        self.listener = listener  # called with every event (the API streams them)

    def log(self, node: str, summary: str, kind: str = "node", ms: int = 0, **data: Any) -> TraceEvent:
        ev = TraceEvent(ts=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                        step=len(self.events) + 1, node=node, kind=kind, summary=summary,
                        data=_jsonable(data), ms=ms)
        self.events.append(ev)
        log.info("[%02d] %-14s %s", ev.step, node, summary)
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(ev.model_dump_json() + "\n")
        if self.listener is not None:
            try:
                self.listener(ev)
            except Exception:  # a broken UI stream must never break the agent
                log.exception("trace listener failed")
        return ev

    @contextmanager
    def timed(self, node: str, kind: str = "tool") -> Iterator[dict[str, Any]]:
        """``with tracer.timed("search_places") as rec: ...; rec["summary"] = ...``"""
        rec: dict[str, Any] = {"summary": "", "data": {}}
        t0 = time.perf_counter()
        try:
            yield rec
        finally:
            self.log(node, rec["summary"], kind=kind, ms=int((time.perf_counter() - t0) * 1000),
                     **rec["data"])


def _jsonable(x: Any) -> Any:
    if isinstance(x, BaseModel):
        return x.model_dump(mode="json")
    if isinstance(x, dict):
        return {str(k): _jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set)):
        return [_jsonable(v) for v in x]
    if isinstance(x, (str, int, float, bool)) or x is None:
        return x
    return json.loads(json.dumps(x, default=str))
