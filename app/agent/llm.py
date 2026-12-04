"""LLM access: one small interface, two implementations.

``OllamaLLM`` calls ``/api/chat`` with ``format=<JSON schema>`` (Ollama structured outputs).
The model is *constrained* to emit JSON matching the Pydantic schema, which is far more
reliable with a 7B model than asking for JSON in the prompt. Output is still validated
with Pydantic, with one repair retry that feeds the validation error back.

``ScriptedLLM`` returns canned objects per schema, so the whole graph is testable
offline and deterministically.

A thin client is used instead of LangChain chat wrappers: the agent only needs
"prompt in, validated object out", and this keeps the dependency surface (and Smart App
Control pins) small.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from typing import Protocol, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

log = logging.getLogger(__name__)
M = TypeVar("M", bound=BaseModel)


class LLMError(RuntimeError):
    """The model could not produce a valid object (after repair)."""


class LLM(Protocol):
    name: str

    def structured(self, system: str, user: str, schema: type[M], *, task: str = "") -> M: ...


#: Output-token cap per task. Normal outputs are far smaller (a parsed request is ~60 tokens);
#: the cap stops a runaway generation in seconds instead of at the HTTP timeout.
MAX_TOKENS = {"parse": 512, "plan": 1024, "synthesize": 1024}
DEFAULT_MAX_TOKENS = 1536


class OllamaLLM:
    def __init__(self, model: str, base_url: str, *, temperature: float = 0.0, num_ctx: int = 8192,
                 timeout: float = 300.0, max_repairs: int = 1):
        self.name = f"ollama:{model}"
        self.model = model
        self.options = {"temperature": temperature, "num_ctx": num_ctx}
        self.max_repairs = max_repairs
        self._client = httpx.Client(base_url=base_url, timeout=timeout)
        self.calls: list[dict] = []  # per-call stats for traces / eval

    def _chat(self, messages: list[dict], schema: dict, max_tokens: int) -> tuple[str, dict]:
        r = self._client.post("/api/chat", json={
            "model": self.model, "messages": messages, "format": schema,
            "stream": False, "options": {**self.options, "num_predict": max_tokens},
        })
        r.raise_for_status()
        data = r.json()
        return data["message"]["content"], data

    def structured(self, system: str, user: str, schema: type[M], *, task: str = "") -> M:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        json_schema = schema.model_json_schema()
        max_tokens = MAX_TOKENS.get(task, DEFAULT_MAX_TOKENS)
        last_err: Exception | None = None
        for attempt in range(self.max_repairs + 1):
            t0 = time.perf_counter()
            try:
                content, raw = self._chat(messages, json_schema, max_tokens)
            except httpx.HTTPError as e:
                raise LLMError(f"{task}: Ollama request failed: {e}") from e
            stat = {"task": task, "attempt": attempt, "ms": int((time.perf_counter() - t0) * 1000),
                    "prompt_tokens": raw.get("prompt_eval_count"), "output_tokens": raw.get("eval_count")}
            self.calls.append(stat)
            if raw.get("done_reason") == "length":
                # cut off mid-JSON: a runaway generation. A repair prompt would run away again, so
                # fail fast and let the caller's fallback (rules / default plan / quotes) answer.
                raise LLMError(f"{task}: output hit the {max_tokens}-token cap after {stat['ms']} ms")
            try:
                return schema.model_validate_json(content)
            except ValidationError as e:
                last_err = e
                log.warning("%s: invalid output (attempt %d): %s", task, attempt, e.errors()[:2])
                messages += [{"role": "assistant", "content": content},
                             {"role": "user", "content": "Your JSON was invalid: "
                              f"{json.dumps(e.errors(include_url=False)[:3], default=str)}. "
                              "Return corrected JSON only."}]
        raise LLMError(f"{task}: no valid {schema.__name__} after repair: {last_err}")


Responder = BaseModel | Callable[[str, str], BaseModel] | Exception


class ScriptedLLM:
    """Test double: ``responses`` maps schema class name -> object, callable(system, user)
    -> object, an Exception to raise, or a list of those consumed in order."""

    name = "scripted"

    def __init__(self, responses: dict[str, Responder | list[Responder]]):
        self.responses = {k: list(v) if isinstance(v, list) else v for k, v in responses.items()}
        self.prompts: list[tuple[str, str, str]] = []  # (schema, system, user)

    def structured(self, system: str, user: str, schema: type[M], *, task: str = "") -> M:
        self.prompts.append((schema.__name__, system, user))
        r = self.responses.get(schema.__name__)
        if isinstance(r, list):
            r = r.pop(0) if len(r) > 1 else r[0]
        if r is None:
            raise LLMError(f"no scripted response for {schema.__name__}")
        if isinstance(r, Exception):
            raise r
        obj = r(system, user) if callable(r) and not isinstance(r, BaseModel) else r
        return schema.model_validate(obj.model_dump() if isinstance(obj, BaseModel) else obj)
