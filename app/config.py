"""Application settings, loaded from environment variables / `.env` (prefix ``FF_``)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """All runtime configuration. Relative paths are resolved against the project root."""

    model_config = SettingsConfigDict(
        env_prefix="FF_", env_file=PROJECT_ROOT / ".env", extra="ignore"
    )

    db_path: Path = Path("data/food.db")
    qdrant_path: Path = Path("data/qdrant")
    qdrant_collection: str = "food_docs"
    # The synthetic demo dataset (seed + its index) lives apart from the live data: the eval
    # needs its labelled places, while the live app serves real OpenStreetMap places.
    demo_dir: Path = Path("data/demo")

    ollama_base_url: str = "http://localhost:11434"
    chat_model: str = "qwen2.5:7b"
    embed_model: str = "nomic-embed-text"
    embed_backend: Literal["ollama", "sentence_transformers", "fake"] = "ollama"
    st_model: str = "BAAI/bge-small-en-v1.5"
    # Prepend "place (type, area) - doc_type:" to chunks before embedding. Off by default:
    # it lowered nDCG@10 in eval/retrieval_bench.md (retrieval is always place-scoped anyway).
    embed_header: bool = False

    default_campus: str = "christ_central"
    ors_api_key: str = ""

    def resolve(self, p: Path) -> Path:
        """Return ``p`` as an absolute path (relative paths are under the project root)."""
        return p if p.is_absolute() else PROJECT_ROOT / p

    @property
    def db_file(self) -> Path:
        return self.resolve(self.db_path)

    @property
    def qdrant_dir(self) -> Path:
        return self.resolve(self.qdrant_path)

    def demo(self) -> "Settings":
        """Settings pointing at the synthetic demo dataset (used by the eval and seed scripts)."""
        d = self.resolve(self.demo_dir)
        return self.model_copy(update={"db_path": d / "food.db", "qdrant_path": d / "qdrant"})


@lru_cache
def get_settings() -> Settings:
    """Cached settings singleton (call ``get_settings.cache_clear()`` in tests)."""
    return Settings()
