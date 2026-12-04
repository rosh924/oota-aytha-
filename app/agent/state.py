"""Agent data models.

Models with a ``(LLM)`` note are what the model must produce (via JSON-schema-constrained
decoding), so they are kept flat with short field descriptions, which 7B models follow well.
Everything else is built by deterministic code.
"""

from __future__ import annotations

from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field
from pydantic.json_schema import SkipJsonSchema

from app.core.schemas import NearMiss, PlaceFilters, PlaceSummary

DietLit = Literal["any", "egg", "veg", "pure_veg", "jain"]
TypeLit = Literal["restaurant", "mess", "tiffin", "canteen", "cafe"]
MealLit = Literal["breakfast", "lunch", "dinner", "snacks"]
AspectLit = Literal["taste", "hygiene", "portion", "value", "service"]
ActionLit = Literal["cost_compare", "draft_message", "visit_checklist", "schedule_visit"]


# ---------------------------------------------------------------- parse (LLM)
class NeedsSpec(BaseModel):
    """(LLM) Structured needs extracted from the user's message. null = not mentioned."""

    diet: DietLit | None = Field(None, description="jain if Jain/no onion-garlic; pure_veg if they "
                                 "refuse non-veg kitchens; veg if vegetarian; egg if eggetarian; null if unsaid")
    diet_is_permanent: bool = Field(False, description="true if stated as identity, e.g. 'I am Jain'")
    budget_per_meal: float | None = Field(None, description="max rupees per meal")
    open_at: str | None = Field(None, description="24h HH:MM the place must be open at, e.g. 'after 9:30 PM' -> '21:30'")
    meal: MealLit | None = None
    place_types: list[TypeLit] = Field(default_factory=list)
    max_distance_km: float | None = None
    priorities: list[AspectLit] = Field(default_factory=list, description="aspects the user says matter")
    soft_prefs: list[str] = Field(default_factory=list, description="nice-to-haves e.g. 'spicy', 'home-style'")
    wants_monthly_plan: bool = Field(False, description="considering a monthly mess / tiffin plan")
    max_monthly_price: float | None = None
    requested_actions: list[ActionLit] = Field(default_factory=list)
    # Rules only (app.core.dishes). Hidden from the JSON schema sent to the model: when it was visible,
    # qwen2.5:7b filled it with an endless list ("no non-veg or non-satvik or ...") until the 300 s timeout.
    dishes: SkipJsonSchema[list[str]] = Field(default_factory=list)


# ---------------------------------------------------------------- plan (LLM)
class SubTask(BaseModel):
    """(LLM) One independent search."""

    kind: Literal["find_food", "find_mess_plan"]
    place_types: list[TypeLit] = Field(default_factory=list, description="empty = any type")
    meal: MealLit | None = None
    retrieval_query: str = Field(description="short query to search reviews, e.g. 'clean kitchen Jain dinner'")
    apply_hours: bool = Field(True, description="whether the user's opening-time need applies")
    apply_budget: bool = Field(True, description="whether the per-meal budget applies")


class Plan(BaseModel):
    """(LLM)"""

    subtasks: list[SubTask] = Field(min_length=1, max_length=3)
    actions: list[ActionLit] = Field(default_factory=list)


# ---------------------------------------------------------------- synthesis (LLM)
class AspectNote(BaseModel):
    aspect: AspectLit
    summary: str = Field(description="max 25 words, only from the cited reviews")
    sentiment: Literal["pos", "neg", "mixed"]
    citations: list[str] = Field(description="cite ids like R12 that support this summary")


class PlaceNotes(BaseModel):
    """(LLM) Cited aspect notes for one place. The only free text the LLM writes is inside
    notes that must cite evidence; required + min_length=1 because with constrained decoding
    an optional list was simply left empty (observed live)."""

    aspects: list[AspectNote] = Field(min_length=1, max_length=5)


class PlaceVerdict(BaseModel):
    place_id: int
    verdict: str = Field(description="1-2 sentences; do not restate prices or hours")
    aspects: list[AspectNote] = Field(default_factory=list)
    caveat: str = ""


class Synthesis(BaseModel):
    """(LLM)"""

    places: list[PlaceVerdict]
    summary: str = ""  # not produced by the LLM any more (uncheckable prose); kept for compatibility


# ---------------------------------------------------------------- deterministic results
class EvidenceRef(BaseModel):
    cite_id: str
    place_id: int
    place_name: str
    doc_type: str
    text: str
    sentiment: str | None = None


class Relaxation(BaseModel):
    constraint: str
    old: Any
    new: Any
    note: str


class GuardReport(BaseModel):
    hallucinated_places: list[int] = Field(default_factory=list)
    constraint_violations: list[str] = Field(default_factory=list)
    invalid_citations: list[str] = Field(default_factory=list)
    dropped_notes: int = 0
    fallback_places: list[int] = Field(default_factory=list)
    retried: bool = False

    @property
    def needs_retry(self) -> bool:
        return bool(self.hallucinated_places or self.constraint_violations or self.dropped_notes >= 2)


class SubtaskResult(BaseModel):
    subtask: SubTask
    filters: PlaceFilters
    places: list[PlaceSummary] = Field(default_factory=list)
    verdicts: list[PlaceVerdict] = Field(default_factory=list)
    summary: str = ""
    evidence: dict[int, list[EvidenceRef]] = Field(default_factory=dict)
    relaxations: list[Relaxation] = Field(default_factory=list)
    reformulations: list[str] = Field(default_factory=list)
    hard_near_misses: list[NearMiss] = Field(default_factory=list)
    considered: int = 0
    excluded: dict[str, int] = Field(default_factory=dict)  # constraint -> places failing it
    comparison: str = ""  # deterministic 'In short' line (render.comparison_line)
    notes: list[str] = Field(default_factory=list)
    guard: GuardReport = Field(default_factory=GuardReport)


class ActionResult(BaseModel):
    action: ActionLit
    place_id: int | None = None
    title: str
    content: str
    data: dict[str, Any] = Field(default_factory=dict)


class AgentAnswer(BaseModel):
    message: str
    needs: NeedsSpec
    needs_sources: dict[str, str] = Field(default_factory=dict)
    profile_applied: list[str] = Field(default_factory=list)
    plan: Plan
    plan_repairs: list[str] = Field(default_factory=list)
    results: list[SubtaskResult]
    actions: list[ActionResult] = Field(default_factory=list)
    sources: list[EvidenceRef] = Field(default_factory=list)
    markdown: str = ""
    trace_path: str | None = None


class AgentState(TypedDict, total=False):
    """LangGraph state. Each node returns only the keys it changes."""

    message: str
    user_id: str
    needs: NeedsSpec
    needs_sources: dict[str, str]
    profile_applied: list[str]
    plan: Plan
    plan_raw: Plan                   # planner output before repair (for tool-choice eval)
    plan_repairs: list[str]
    cursor: int                      # index of the subtask being worked on
    work: SubtaskResult              # current subtask, being built up
    attempts: dict[str, int]         # "relax" / "reformulate" / "synth" counters for current subtask
    soft_misses: list[NearMiss]      # places failing only a soft constraint (relax candidates)
    route: str                       # routing decision of the last grade/guard node
    draft: Synthesis                 # latest LLM synthesis, before the guard
    guard_feedback: str
    redo: list[int]                  # place ids to re-synthesise after a failed guard check
    results: list[SubtaskResult]
    actions: list[ActionResult]
    answer: AgentAnswer
