"""Live tests against the real local model. Skipped unless Ollama has the configured chat model.

    python -m pytest -m ollama -q
"""

import httpx
import pytest

from app.agent.llm import OllamaLLM
from app.agent.nodes.understand import merge_with_rules, repair_plan
from app.agent import prompts
from app.agent.rules import extract_all
from app.agent.state import NeedsSpec, Plan
from app.config import Settings
from tests.agent_helpers import EXAMPLE


def _model_available() -> bool:
    s = Settings()
    try:
        tags = httpx.get(s.ollama_base_url + "/api/tags", timeout=2).json()
    except (httpx.HTTPError, ValueError):
        return False
    return any(m["name"].split(":latest")[0] == s.chat_model for m in tags.get("models", []))


pytestmark = [pytest.mark.ollama, pytest.mark.skipif(not _model_available(), reason="chat model not available")]


@pytest.fixture(scope="module")
def llm():
    s = Settings()
    return OllamaLLM(s.chat_model, s.ollama_base_url)


def test_live_parse_example(llm):
    raw = llm.structured(prompts.PARSE_SYSTEM, EXAMPLE, NeedsSpec, task="parse")
    needs, _, _ = merge_with_rules(raw, extract_all(EXAMPLE))
    assert needs.diet == "jain" and needs.budget_per_meal == 100 and needs.open_at == "21:30"
    assert needs.wants_monthly_plan and "hygiene" in needs.priorities
    assert raw.diet == "jain"  # the model itself should get the diet right


def test_live_plan_example(llm):
    needs, _, _ = merge_with_rules(NeedsSpec(), extract_all(EXAMPLE))
    raw = llm.structured(prompts.PLAN_SYSTEM.format(tools="(see actions)"),
                         prompts.plan_user(EXAMPLE, needs.model_dump_json()), Plan, task="plan")
    fixed, _ = repair_plan(raw, needs, EXAMPLE)
    assert {s.kind for s in fixed.subtasks} == {"find_food", "find_mess_plan"}
    assert "cost_compare" in fixed.actions
