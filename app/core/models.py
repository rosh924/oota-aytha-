"""Pydantic models for the data layer.

``*In`` models are what loaders/importers produce and the repository writes. They are
validated once at the boundary so bad rows fail early with a clear message.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.enums import (
    Aspect,
    AuthorKind,
    DietTag,
    DocType,
    ItemDiet,
    Meal,
    PlaceType,
    Sentiment,
    Source,
)
from app.core.timeutils import parse_time, to_hhmm


class OpeningHoursIn(BaseModel):
    opens: str
    closes: str
    meal: Meal = Meal.ALL
    weekday: int | None = Field(default=None, ge=0, le=6, description="0=Mon; None=every day")

    @field_validator("opens", "closes", mode="before")
    @classmethod
    def _normalise(cls, v: str) -> str:
        return to_hhmm(parse_time(str(v)))


class MenuItemIn(BaseModel):
    name: str
    price: float = Field(gt=0)
    diet: ItemDiet
    meal: Meal = Meal.ALL


class MealPlanIn(BaseModel):
    name: str
    meals_per_day: int = Field(ge=1, le=4)
    monthly_price: float = Field(gt=0)
    diet: ItemDiet = ItemDiet.VEG
    notes: str = ""


class DocumentIn(BaseModel):
    doc_type: DocType
    text: str = Field(min_length=3)
    rating: float | None = Field(default=None, ge=1, le=5)
    author_kind: AuthorKind = AuthorKind.STUDENT
    created_at: str | None = None
    # Filled by the aspect tagger if left empty.
    aspects: list[Aspect] = Field(default_factory=list)
    sentiment: Sentiment | None = None


class PlaceIn(BaseModel):
    """A place plus everything attached to it, ready to be written to SQLite."""

    module: str = "food"
    name: str = Field(min_length=2)
    type: PlaceType
    area: str
    address: str = ""
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    price_per_meal_min: float | None = Field(default=None, gt=0)
    price_per_meal_max: float | None = Field(default=None, gt=0)
    diet_tags: list[DietTag] = Field(default_factory=list)
    contact_whatsapp: str | None = None
    menu_photo_url: str | None = None
    synthetic: bool = False
    source: Source = Source.MANUAL

    hours: list[OpeningHoursIn] = Field(default_factory=list)
    menu: list[MenuItemIn] = Field(default_factory=list)
    plans: list[MealPlanIn] = Field(default_factory=list)
    documents: list[DocumentIn] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_consistency(self) -> "PlaceIn":
        tags = set(self.diet_tags)
        if DietTag.VEG_ONLY in tags and tags & {DietTag.EGG, DietTag.NON_VEG}:
            raise ValueError(f"{self.name}: veg_only conflicts with egg/non_veg tags")
        lo, hi = self.price_per_meal_min, self.price_per_meal_max
        if lo is not None and hi is not None and lo > hi:
            raise ValueError(f"{self.name}: price_per_meal_min > price_per_meal_max")
        if (self.lat is None) != (self.lon is None):
            raise ValueError(f"{self.name}: lat and lon must both be set or both empty")
        return self

    @property
    def dedup_key(self) -> str:
        """Normalised ``name|area`` used to merge duplicate submissions of the same place."""
        norm = lambda s: " ".join(s.lower().replace(".", " ").split())  # noqa: E731
        return f"{norm(self.name)}|{norm(self.area)}"
