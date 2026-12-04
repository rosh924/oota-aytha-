"""Build eval/report.md from a run directory (metrics.json, scores.jsonl, ragas_*.json).

    python -m eval.report eval/runs/<stamp>        # default: newest run

Numbers are generated; the hand-written interpretation lives in eval/findings.md and is
included verbatim, so regenerating the report never overwrites the analysis.
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

from app.config import get_settings
from eval.run_eval import EVAL_DIR

FINDINGS = EVAL_DIR / "findings.md"


def _fmt(v, pct=False, nd=3):
    if v is None:
        return "–"
    if isinstance(v, bool):
        return "✓" if v else "✗"
    if isinstance(v, float):
        return f"{v:.1f}%" if pct else f"{v:.{nd}f}".rstrip("0").rstrip(".") if nd else f"{v:.0f}"
    return f"{v}%" if pct else str(v)


def _table(head: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def _rel(p: Path) -> str:
    try:
        return p.relative_to(EVAL_DIR.parent).as_posix()
    except ValueError:
        return p.as_posix()


def _judges(run: Path) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(run.glob("ragas_*.json"))]


def _agreement(a: dict, b: dict) -> str:
    common = [k for k, v in a.items() if v is not None and b.get(k) is not None]
    if len(common) < 3:
        return "too few common rows"
    x, y = [a[k] for k in common], [b[k] for k in common]
    mad = statistics.mean(abs(i - j) for i, j in zip(x, y))
    try:
        r = statistics.correlation(x, y)
    except statistics.StatisticsError:
        r = float("nan")
    return f"n={len(common)}, mean |diff| = {mad:.2f}, Pearson r = {r:.2f}"


def build(run: Path) -> str:
    m = json.loads((run / "metrics.json").read_text(encoding="utf-8"))
    rows = [json.loads(x) for x in (run / "scores.jsonl").read_text(encoding="utf-8").splitlines() if x]
    answers = {json.loads(x)["id"]: json.loads(x) for x in (run / "answers.jsonl").read_text(encoding="utf-8").splitlines() if x}
    judges = _judges(run)
    main = judges[0] if judges else None
    meta = json.loads((run / "run.json").read_text(encoding="utf-8")) if (run / "run.json").exists() else {}
    model = meta.get("chat_model") or get_settings().chat_model

    L = [f"# Evaluation report: Oota Aytha? agent",
         "",
         f"Run `{run.name}` · agent model `{model}` · {m['queries']} labelled queries · "
         f"synthetic demo data (40 places). Reproduce: `python -m eval.run_eval`, then "
         f"`python -m eval.ragas_eval {_rel(run)}` and `python -m eval.report`.",
         ""]
    if FINDINGS.exists():
        L += [FINDINGS.read_text(encoding="utf-8").strip(), ""]

    head = [["Hard-constraint violations (labelled, independent checker)", f"{m['violating_places']} / {m['places_shown']} places shown ({m['violation_rate_pct']}%)", "0 %"],
            ["Correct refusals on impossible queries", _fmt(m["refusal_accuracy_pct"], pct=True), "100 %"],
            ["False 'nothing fits' (valid answer existed)", m["false_empty"], "0"],
            ["Precision@3 (hidden quality labels)", _fmt(m["p_at_3"]), f"nearest-3 baseline {_fmt(m['baseline_p_at_3'])}"],
            ["Recall@3 (of min(3, relevant pool))", _fmt(m["recall_at_3"]), ""],
            ["Tool choice exact match: raw LLM plan → after repair", f"{_fmt(m['tools_exact_raw_pct'], pct=True)} → {_fmt(m['tools_exact_final_pct'], pct=True)}", ""],
            ["Tool choice Jaccard: raw → repaired", f"{_fmt(m['tools_jaccard_raw'])} → {_fmt(m['tools_jaccard_final'])}", ""],
            ["Memory follow-ups correct", _fmt(m["memory_accuracy_pct"], pct=True), "100 %"],
            ["Citation validity of shown notes", _fmt(m["citation_validity_pct"], pct=True), "100 % (enforced by guard)"],
            ["Raw LLM note validity (before the guard)", _fmt(m["llm_raw_note_validity_pct"], pct=True), f"{m['llm_notes_dropped_by_guard']} of {m['llm_notes_produced']} notes dropped"]]
    for j in judges:
        f, r = j["faithfulness"]["summary"], j["answer_relevancy"]["summary"]
        head.append([f"RAGAS faithfulness (judge {j['judge']})", f"{_fmt(f['mean'])} ({f['scored']}/{f['n']} scored, {f['nan']} NaN)", ""])
        head.append([f"RAGAS answer relevancy (judge {j['judge']})", f"{_fmt(r['mean'])} ({r['scored']}/{r['n']} scored, {r['nan']} NaN)", ""])
    head.append(["Latency p50 / p95 / max", f"{m['latency_p50_s']} s / {m['latency_p95_s']} s / {m['latency_max_s']} s", ""])
    L += ["## Headline numbers", "", _table(["Metric", "Result", "Target / comparison"], head), ""]

    L += ["## Hard constraints", ""]
    viol = [(r["id"], v) for r in rows if "violations" in r for v in r["violations"]]
    L += [_table(["Query", "Place", "Sub-task", "Violated"], [[q, v["place"], v["subtask"], ", ".join(v["violations"])] for q, v in viol])
          if viol else "No recommended place violated a labelled diet, budget, hours or plan constraint.", ""]
    meal = [(r["id"], n) for r in rows for n in r.get("meal_time_mismatches", [])]
    L += [f"Secondary check (not a hard constraint in the brief): **{len(meal)}** recommended place(s) are not "
          f"open during the meal window the user named (e.g. 'lunch' at a place open 18:00–01:00 with hours tagged 'all')."
          + ("" if not meal else " " + "; ".join(f"{q}: {n}" for q, n in meal)), ""]

    L += ["## Parsing of hard constraints (after rules + profile)", "",
          _table(["Field", "Accuracy"], [[k, _fmt(v, pct=True)] for k, v in m["parse_accuracy_pct"].items()]), ""]

    L += ["## Self-correction", "",
          f"Triggered {m['self_correction_triggered']} time(s); the next measurement improved in "
          f"{m['self_correction_improved']}. Guard re-synthesis retries: {m['guard_retries']}; "
          f"places that fell back to quoted reviews: {m['fallback_places']}.", ""]

    if len(judges) >= 2:
        a, b = judges[0], judges[1]
        L += ["## LLM-judge agreement", "",
              f"- Faithfulness, {a['judge']} vs {b['judge']}: {_agreement(a['faithfulness']['per_query'], b['faithfulness']['per_query'])}",
              f"- Answer relevancy, {a['judge']} vs {b['judge']}: {_agreement(a['answer_relevancy']['per_query'], b['answer_relevancy']['per_query'])}",
              ""]

    cats = m["by_category"]
    L += ["## By category", "",
          _table(["Category", "n", "Violating places", "P@3", "Baseline P@3", "Tools exact (repaired)", "Mean latency"],
                 [[c, v["n"], v["violating_places"], _fmt(v["p_at_3"]), _fmt(v["baseline_p_at_3"]),
                   _fmt(v["tools_exact_final"], pct=True), f"{_fmt(v['latency_s'], nd=1)} s"] for c, v in cats.items()]), ""]

    per = []
    for r in rows:
        if "error" in r:
            per.append([r["id"], r["category"], "ERROR", r["error"][:60], "", "", "", "", "", ""])
            continue
        f = main["faithfulness"]["per_query"].get(r["id"]) if main else None
        rel = main["answer_relevancy"]["per_query"].get(r["id"]) if main else None
        parse_miss = [k for k, ok in r["parse"].items() if not ok]
        per.append([r["id"], r["category"], r["places_shown"], len(r["violations"]), _fmt(r["p_at_3"], nd=2),
                    _fmt(r["baseline_p_at_3"], nd=2), ("✓" if r["tools_exact_raw"] else "✗") + " → " + ("✓" if r["tools_exact_final"] else "✗"),
                    ", ".join(parse_miss) or "–", f"{_fmt(f, nd=2)} / {_fmt(rel, nd=2)}", f"{r['latency_s']:.1f}"])
    L += ["## Per query", "",
          "Tools: raw LLM plan → after `repair_plan` (exact match with the expected tool set). "
          "RAGAS: faithfulness / relevancy from the first judge.", "",
          _table(["id", "category", "places", "viol.", "P@3", "base P@3", "tools", "parse misses", "RAGAS F / R", "s"], per), ""]

    tool_miss = [r for r in rows if "error" not in r and not r["tools_exact_final"]]
    if tool_miss:
        L += ["### Tool-choice mismatches after repair", "",
              _table(["id", "expected", "got"], [[r["id"], ", ".join(r["tools_expected"]), ", ".join(r["tools_final"])] for r in tool_miss]), ""]

    L += ["## Method", "",
          "- **Labels** (`eval/queries.json`): hard constraints a careful reader takes from each message "
          "(plus saved preferences for memory follow-ups), expected sub-tasks and actions, and priorities. "
          "Answers are checked against these labels, never against the agent's own parse.",
          "- **Violations** (`eval/checks.py`): an independent re-implementation of the diet / budget / hours / plan "
          "rules over raw SQL. A test asserts it agrees with `search_places` on 525 filter combinations.",
          "- **Relevance** for P@3: passes the labelled hard constraints, serves during the named meal, within "
          "5 km, and the hidden seed profile is good on at least one priority and bad on none (no priorities: "
          "taste and hygiene not bad). The profiles are generated with the data and never reach the agent.",
          "- **Baseline**: the 3 nearest places that pass the hard constraints (no reviews). The agent orders "
          "candidates by distance too, so P@3 above the baseline can only come from relaxation or sub-task scoping.",
          "- **RAGAS** (`eval/ragas_eval.py`, ragas 0.4): faithfulness judges only the LLM-written aspect notes "
          "against the retrieved review texts (facts like price and hours come from SQL); answer relevancy is "
          "computed for answerable queries only, because RAGAS scores a correct refusal as noncommittal (0).",
          "",
          "## Caveats", "",
          "- 30 queries over 40 **synthetic** places: good for finding failure modes, too small for fine-grained comparisons.",
          "- Relevance labels come from the same generator as the reviews, so P@3 measures whether the agent surfaces "
          "places whose *reviews* are good on the priority; it is not a human judgement.",
          "- The RAGAS judges are small local models (7B and 4B); the main judge is the agent's own model "
          "(self-preference bias). Treat RAGAS numbers as a smoke signal, read with the agreement section.",
          "- Single run. Agent and judges use temperature 0, but Ollama on a GPU is not bit-for-bit "
          "deterministic, so a rerun can differ on a few queries.", ""]
    return "\n".join(L)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir", type=Path, nargs="?")
    a = ap.parse_args()
    run = a.run_dir or max((EVAL_DIR / "runs").iterdir())
    (EVAL_DIR / "report.md").write_text(build(run), encoding="utf-8")
    print(f"wrote {EVAL_DIR / 'report.md'} from {run}")


if __name__ == "__main__":
    main()
