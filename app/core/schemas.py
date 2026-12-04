"""Query-side models shared by retrieval, tools and the API."""

from __future__ import annotations

from datetime import time

from pydantic import BaseModel, Field

from app.core.enums import DietReq, Meal, PlaceType


class PlaceFilters(BaseModel):
    """Constraints for :func:`app.retrieval.place_search.search_places`.

    Hard: ``diet``, ``budget_per_meal``, ``open_at``/``meal``/``weekday``,
    ``needs_monthly_plan``/``max_monthly_price``. Soft (relaxable by the agent):
    ``max_distance_km``. ``place_types`` scopes the search to a sub-task.
    """

    campus: str = "christ_central"
    module: str = "food"
    diet: DietReq = DietReq.ANY
    budget_per_meal: float | None = Field(default=None, gt=0)
    open_at: time | None = None
    meal: Meal | None = None
    weekday: int | None = Field(default=None, ge=0, le=6)
    place_types: list[PlaceType] = Field(default_factory=list)
    max_distance_km: float | None = Field(default=2.0, gt=0)
    needs_monthly_plan: bool = False
    max_monthly_price: float | None = Field(default=None, gt=0)
    include_unknown_price: bool = False
    prefer_dishes: list[str] = Field(default_factory=list, description=(
        "soft: rank places whose name/menu/reviews/listing mention these dishes first (never excludes)"))
    limit: int = Field(default=20, ge=1, le=100)


class MealPlanSummary(BaseModel):
    name: str
    meals_per_day: int
    monthly_price: float
    diet: str


class PlaceSummary(BaseModel):
    """Facts about one place, as returned by place search (no opinions here)."""

    id: int
    name: str
    type: PlaceType
    area: str
    lat: float | None
    lon: float | None
    distance_km: float | None
    price_min: float | None
    price_max: float | None
    effective_price: float | None = Field(
        description="Cheapest menu item compatible with the requested diet (falls back to price_min)"
    )
    diet_tags: list[str]
    hours: list[str] = Field(description='e.g. "19:00-22:30 (dinner)"')
    plans: list[MealPlanSummary] = Field(default_factory=list)
    contact_whatsapp: str | None = None
    synthetic: bool
    matched_dishes: list[str] = Field(default_factory=list, description="requested dishes this place mentions")


class NearMiss(BaseModel):
    """A place that failed exactly one constraint, so the agent can reason about relaxing it."""

    place: PlaceSummary
    failed: str  # "distance" | "budget" | "hours" | "diet" | "plan" | "type"


class PlaceSearchResult(BaseModel):
    places: list[PlaceSummary]
    considered: int
    matched: int = Field(default=0, description="places passing every hard constraint, before `limit`")
    excluded: dict[str, int] = Field(description="constraint -> number of places failing it")
    near_misses: list[NearMiss] = Field(default_factory=list)
