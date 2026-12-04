"""The parse hang (Phase 5 eval, q06/q22 at 300 s): rule-only fields stay out of the model's schema,
and a runaway generation is cut by a token cap and fails fast instead of waiting for the timeout."""

import json

import httpx
import pytest

from app.agent.llm import MAX_TOKENS, LLMError, OllamaLLM
from app.agent.state import NeedsSpec


def _llm(handler) -> OllamaLLM:
    llm = OllamaLLM("qwen2.5:7b", "http://ollama.test")
    llm._client = httpx.Client(base_url="http://ollama.test", transport=httpx.MockTransport(handler))
    return llm


def test_rule_only_dishes_field_is_hidden_from_the_model():
    assert "dishes" not in NeedsSpec.model_json_schema()["properties"]
    assert NeedsSpec(dishes=["biryani"]).dishes == ["biryani"]       # still usable in code


def test_runaway_output_fails_fast_without_a_repair_retry():
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        seen.append(body["options"]["num_predict"])
        return httpx.Response(200, json={"message": {"content": '{"diet": "jain", "soft_prefs": ["no non-veg or'},
                                         "done_reason": "length", "eval_count": body["options"]["num_predict"]})

    with pytest.raises(LLMError, match="token cap"):
        _llm(handler).structured("sys", "Jain dinner", NeedsSpec, task="parse")
    assert seen == [MAX_TOKENS["parse"]]                              # one call, no repair loop


def test_normal_output_is_validated_and_capped_per_task():
    caps = []

    def handler(req: httpx.Request) -> httpx.Response:
        caps.append(json.loads(req.content)["options"]["num_predict"])
        return httpx.Response(200, json={"message": {"content": '{"diet": "veg"}'}, "done_reason": "stop",
                                         "eval_count": 8})

    llm = _llm(handler)
    assert llm.structured("sys", "veg lunch", NeedsSpec, task="parse").diet == "veg"
    llm.structured("sys", "veg lunch", NeedsSpec, task="something_else")
    assert caps == [MAX_TOKENS["parse"], 1536]
