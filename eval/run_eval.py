"""Run the agent on the 30 labelled queries and score it (deterministic metrics).

    python -m eval.run_eval                       # live model; writes eval/runs/<stamp>/
    python -m eval.run_eval --only q06,q19        # a subset
    python -m eval.run_eval --rescore eval/runs/<stamp>   # recompute metrics from saved answers

The demo DB and vector index (``data/demo``) are copied to a temp folder first: the user's ``data/food.db`` is never
written to (memory queries create profiles), runs are reproducible, and the running web server's
lock on the embedded Qdrant folder doesn't matter. LLM-judge metrics are a separate step
(``python -m eval.ragas_eval <run dir>``) because they are slow and noisy.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import tempfile
import time
from datetime import datetime
from pathlib import Path

from app.agent.state import AgentAnswer
from app.config import PROJECT_ROOT, get_settings
from app.memory.profile import get_profile
from eval.checks import load_facts, load_queries
from eval.metrics import aggregate, score_query

EVAL_DIR = PROJECT_ROOT / "eval"
QUERIES = EVAL_DIR / "queries.json"


def ragas_inputs(ans: AgentAnswer) -> dict:
    """question / contexts / two responses: ``response_notes`` = only the LLM-written aspect notes
    (what faithfulness should judge: prices, hours and distances come from SQL, not from the
    contexts); ``response_full`` = the user-facing text without the source list (for relevancy)."""
    names = {p.id: p.name for r in ans.results for p in r.places}
    contexts, notes = [], []
    for r in ans.results:
        fallback = set(r.guard.fallback_places)
        for p in r.places:
            contexts += [f"[{p.name}] ({e.doc_type}) {e.text}" for e in r.evidence.get(p.id, [])]
        for v in r.verdicts:
            if v.place_id in fallback:
                continue  # verbatim quotes, not LLM claims
            notes += [f"{names.get(v.place_id, '')}: {n.aspect} - {n.summary.rstrip('.')}." for n in v.aspects]
    full = ans.markdown.split("**Sources**")[0]
    full = re.sub(r"\[[RTM][\d.]+\]", "", full)
    full = re.sub(r"[*_#>`]|👍|👎|➖|⚠️", "", full)
    return {"question": ans.message, "contexts": contexts, "response_notes": " ".join(notes),
            "response_full": re.sub(r"\n{2,}", "\n", full).strip()}


def _isolated_settings(tmp: Path):
    s = get_settings().demo()  # labelled synthetic dataset, never the live real-world data
    if not s.db_file.exists():
        raise SystemExit(f"demo dataset missing at {s.db_file}: run "
                         "python -m scripts.seed_db --demo, then python -m scripts.ingest --demo")
    shutil.copy2(s.db_file, tmp / "food.db")
    shutil.copytree(s.qdrant_dir, tmp / "qdrant", ignore=shutil.ignore_patterns(".lock"))  # server may hold it
    return s.model_copy(update={"db_path": tmp / "food.db", "qdrant_path": tmp / "qdrant"})


def run(only: set[str] | None = None) -> Path:
    from app.agent.runner import FoodAgent  # heavy import only when running live

    queries = [q for q in load_queries(QUERIES) if not only or q.id in only]
    out = EVAL_DIR / "runs" / datetime.now().strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True)
    tmp = Path(tempfile.mkdtemp(prefix="ff_eval_"))
    agent = FoodAgent.from_settings(_isolated_settings(tmp))
    agent.trace_dir = out / "traces"
    agent.conn.execute("DELETE FROM user_profiles WHERE user_id LIKE 'eval%'")
    agent.conn.commit()
    print(f"model={agent.settings.chat_model}  queries={len(queries)}  out={out}")
    (out / "run.json").write_text(json.dumps({"chat_model": agent.settings.chat_model,
        "embed_model": agent.settings.embed_model, "queries": [q.id for q in queries],
        "started": datetime.now().isoformat(timespec="seconds")}, indent=1), encoding="utf-8")
    try:
        with (out / "answers.jsonl").open("w", encoding="utf-8") as f:
            for i, q in enumerate(queries, 1):
                user = q.user or f"eval_{q.id}"
                rec: dict = {"id": q.id, "user": user, "message": q.message}
                try:
                    for s in q.setup:
                        agent.ask(s, user)
                    t0 = time.perf_counter()
                    ans, tracer = agent.ask(q.message, user)
                    rec["latency_ms"] = int((time.perf_counter() - t0) * 1000)
                    trace = [e.model_dump(mode="json") for e in tracer.events]
                    plan_ev = next((e for e in trace if e["node"] == "plan"), None)
                    rec |= {"answer": ans.model_dump(mode="json"), "trace": trace,
                            "plan_raw": (plan_ev or {}).get("data", {}).get("raw_plan"),
                            "profile_after": get_profile(agent.conn, user).model_dump(mode="json"),
                            "ragas": ragas_inputs(ans)}
                    places = sum(len(r.places) for r in ans.results)
                    print(f"[{i:02d}/{len(queries)}] {q.id} {q.category:<11} {places} places  {rec['latency_ms'] / 1000:.1f}s")
                except Exception as e:  # keep going; the error is scored as a failure
                    rec["error"] = f"{type(e).__name__}: {e}"
                    print(f"[{i:02d}/{len(queries)}] {q.id} ERROR {rec['error']}")
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush()
    finally:
        agent.close()
        shutil.rmtree(tmp, ignore_errors=True)
    rescore(out)
    return out


def rescore(run_dir: Path) -> dict:
    """(Re)compute deterministic metrics from ``answers.jsonl`` -> scores.jsonl + metrics.json."""
    from app.data.db import connect

    queries = {q.id: q for q in load_queries(QUERIES)}
    records = [json.loads(x) for x in (run_dir / "answers.jsonl").read_text(encoding="utf-8").splitlines() if x]
    conn = connect(get_settings().demo().db_file)
    try:
        facts = load_facts(conn)
    finally:
        conn.close()
    rows = [score_query(queries[r["id"]], r, facts) for r in records]
    agg = aggregate(rows)
    (run_dir / "scores.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                                          encoding="utf-8")
    (run_dir / "metrics.json").write_text(json.dumps(agg, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in agg.items() if k != "by_category"}, indent=1, ensure_ascii=False))
    return agg


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", help="comma-separated query ids")
    ap.add_argument("--rescore", type=Path, help="run dir to rescore without calling the model")
    a = ap.parse_args()
    if a.rescore:
        rescore(a.rescore)
    else:
        run(set(a.only.split(",")) if a.only else None)


if __name__ == "__main__":
    main()
