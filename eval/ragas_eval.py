"""RAGAS faithfulness + answer relevancy over a saved eval run (judge = local Ollama model).

    python -m eval.ragas_eval eval/runs/<stamp>
    python -m eval.ragas_eval eval/runs/<stamp> --judge llama3.1:8b   # a different judge model

* faithfulness: ``response_notes`` (only the LLM-written aspect notes) vs the retrieved
  review/tip/menu texts (each prefixed with its place name). Prices/hours/distances come from
  SQL and are not judged here; the deterministic eval checks those.
* answer_relevancy: ``response_full`` (user-facing answer, no source list) vs the question.
  Only answerable queries: RAGAS scores a correct refusal as "noncommittal" = 0, which would
  punish the right behaviour.

Caveat for the report: a 7B judge is noisy, and judging the same model that wrote the answer
(qwen2.5:7b by default) risks self-preference bias. Rows the judge fails to parse come back
as NaN and are counted, not silently dropped.
"""

from __future__ import annotations

import argparse
import json
import math
import time
import warnings
from pathlib import Path

from app.config import get_settings


def _samples(records: list[dict]):
    from ragas.dataset_schema import SingleTurnSample

    faith, rel = [], []
    for r in records:
        g = r.get("ragas")
        if not g:
            continue
        if g["response_notes"] and g["contexts"]:
            faith.append((r["id"], SingleTurnSample(user_input=g["question"], response=g["response_notes"],
                                                     retrieved_contexts=g["contexts"])))
        if any(res["places"] for res in r["answer"]["results"]):
            rel.append((r["id"], SingleTurnSample(user_input=g["question"], response=g["response_full"])))
    return faith, rel


def _evaluate(samples, metric, run_config) -> dict[str, float]:
    from ragas import EvaluationDataset, evaluate

    if not samples:
        return {}
    res = evaluate(EvaluationDataset(samples=[s for _, s in samples]), metrics=[metric],
                   run_config=run_config, show_progress=True, raise_exceptions=False)
    col = res.to_pandas()[metric.name].tolist()
    return {qid: (None if v is None or (isinstance(v, float) and math.isnan(v)) else round(float(v), 3))
            for (qid, _), v in zip(samples, col)}


def _summary(scores: dict[str, float | None]) -> dict:
    vals = [v for v in scores.values() if v is not None]
    return {"n": len(scores), "scored": len(vals), "nan": len(scores) - len(vals),
            "mean": round(sum(vals) / len(vals), 3) if vals else None,
            "min": min(vals) if vals else None}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run_dir", type=Path)
    ap.add_argument("--judge", help="Ollama chat model used as the judge (default: the agent's model)")
    ap.add_argument("--timeout", type=int, default=900, help="seconds per judge call")
    a = ap.parse_args()

    warnings.filterwarnings("ignore", category=DeprecationWarning)
    from langchain_ollama import ChatOllama, OllamaEmbeddings
    from ragas import RunConfig
    from ragas.embeddings import LangchainEmbeddingsWrapper
    from ragas.llms import LangchainLLMWrapper
    from ragas.metrics import Faithfulness, ResponseRelevancy

    s = get_settings()
    judge_model = a.judge or s.chat_model
    llm = LangchainLLMWrapper(ChatOllama(model=judge_model, base_url=s.ollama_base_url, temperature=0,
                                         num_ctx=8192))
    emb = LangchainEmbeddingsWrapper(OllamaEmbeddings(model=s.embed_model, base_url=s.ollama_base_url))
    rc = RunConfig(timeout=a.timeout, max_workers=1, max_retries=2)  # one local GPU: serial calls

    records = [json.loads(x) for x in (a.run_dir / "answers.jsonl").read_text(encoding="utf-8").splitlines() if x]
    faith, rel = _samples(records)
    print(f"judge={judge_model}  faithfulness samples={len(faith)}  relevancy samples={len(rel)}")
    t0 = time.perf_counter()
    f_scores = _evaluate(faith, Faithfulness(llm=llm), rc)
    r_scores = _evaluate(rel, ResponseRelevancy(llm=llm, embeddings=emb), rc)
    out = {"judge": judge_model, "embeddings": s.embed_model, "minutes": round((time.perf_counter() - t0) / 60, 1),
           "faithfulness": {"summary": _summary(f_scores), "per_query": f_scores},
           "answer_relevancy": {"summary": _summary(r_scores), "per_query": r_scores}}
    name = "ragas_" + judge_model.replace(":", "_").replace("/", "_") + ".json"  # one file per judge
    (a.run_dir / name).write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: v["summary"] if isinstance(v, dict) and "summary" in v else v for k, v in out.items()}, indent=1))


if __name__ == "__main__":
    main()
