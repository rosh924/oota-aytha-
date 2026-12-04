"""Request/response models of the HTTP API (agent and domain models are reused as-is)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.agent.state import AgentAnswer
from app.agent.trace import TraceEvent
from app.core.models import MenuItemIn


class AskRequest(BaseModel):
    message: str = Field(min_length=2, max_length=1000)
    user_id: str = Field(default="demo", pattern=r"^[A-Za-z0-9_.\-]{1,40}$")


class AskResponse(BaseModel):
    answer: AgentAnswer
    trace: list[TraceEvent]
    session_id: str
    trace_file: str | None = None


class Health(BaseModel):
    status: str
    chat_model: str
    ollama: bool
    model_available: bool
    places: int
    synthetic_places: int
    documents: int
    index: dict[str, Any] | None
    ocr_available: bool


class Campus(BaseModel):
    id: str
    name: str
    lat: float
    lon: float


class MenuSubmission(BaseModel):
    """What a student confirms after reviewing an OCR preview. ``items`` need an explicit diet
    each (the schema has no default): diet is a hard constraint and is never guessed."""

    text: str = Field(min_length=3, max_length=5000)
    items: list[MenuItemIn] = Field(default_factory=list, max_length=60)


class MenuSaved(BaseModel):
    cite_id: str
    items_added: int
    chunks_indexed: int
