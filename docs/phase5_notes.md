# Phase 5: Evaluation (+ real OpenStreetMap places, UI redesign)

## What was built
| Piece | File |
|-------|------|
| 30 labelled queries (normal, multi-part, impossible, memory follow-ups) with hidden ground truth | `eval/queries.json` |
| Runner: isolated copy of the **demo** DB per run, agent answers, traces, per-query scores | `eval/run_eval.py` |
| Independent checks: hard-constraint violations, P@3/R@3 vs a nearest-3 baseline, tool choice, parse accuracy, memory, citations | `eval/checks.py`, `eval/metrics.py` |
| RAGAS 0.4.4 (faithfulness, answer relevancy) with two local judges | `eval/ragas_eval.py` |
| Report generator + hand-written findings | `eval/report.py` → `eval/report.md`, `eval/findings.md` |
| **Real places:** OpenStreetMap importer (Overpass, mirrors + backoff, snapshot), CLI, tests | `app/data/importers/osm.py`, `scripts/import_osm.py`, `tests/test_import_osm.py` |
| Demo data moved to `data/demo/` (`Settings.demo()`, `--demo` flags) so the eval stays reproducible | `app/config.py`, `scripts/seed_db.py`, `scripts/ingest.py` |
| UI redesign "Oota Aytha?": poster hero, cravings, plate builder, thali loader, My plate compare, motion layer | `web/` (ES modules in `web/js/`) |
| `matched` count in place search (places passing before `limit`) | `app/retrieval/place_search.py` |
| Tests: 161 in total (OSM importer, dish ranking, meal windows, rules, plan repair, guard) | `tests/` |

## Headline numbers (synthetic demo data, qwen2.5:7b; three runs)
| Metric | Run 1 | After fixes | + meal windows |
|---|---|---|---|
| Hard-constraint violations | 0 / 121 | 0 / 121 | **0 / 121** |
| Precision@3 (nearest-3 baseline 0.712) | 0.66 | 0.673 | **0.712** (ties) |
| Meal-time mismatches shown | 9 | 8 | **0** |
| Tool choice exact after `repair_plan` (raw plan) | 70 % (56.7) | 100 % (70) | **100 %** (70) |
| Diet parse | 96.7 % | 100 % | 100 % |
| Refusals / memory / citation validity | 100 / 100 / 100 % | same | same |
| RAGAS faithfulness, qwen / gemma | 0.899 / 0.992 | 0.911 / 0.970 | 0.932 / 0.978 |
| RAGAS answer relevancy, qwen / gemma | 0.549 / 0.233 | 0.578 / 0.297 | 0.588 / 0.236 |
| Latency p50 / p95 / max | 16 / 43 / 322 s | 14 / 304 / 319 s | 13.6 / 304 / 319 s |

After the parse-hang fix (run `20261204-222548`): latency p50 / p95 / max **16.7 / 37 / 39 s**, with
everything else unchanged (0 violations, P@3 0.712, tools 100 % after repair).

Runs: `20261204-170111`, `20261204-181326`, `20261204-190834`. Full analysis: `eval/findings.md`. Full tables: `eval/report.md`.

## Decisions to defend
1. **Code-checked metrics first, LLM-judged metrics second.** Violations, refusals and citation validity
   are computed by an independent checker against hidden labels. They are exact and reproducible.
   RAGAS is reported, but with two judges, because the judge changes the number (relevancy 0.55 vs 0.23).
2. **A trivial baseline next to every ranking metric.** "The 3 nearest valid places" is what a SQL
   query alone gives. The agent losing to it (0.66 vs 0.71) is reported, and the root cause was found
   (`meal` never parsed) instead of tuning until the number looked good.
3. **RAGAS on answerable queries only, and faithfulness on LLM-written notes only.** RAGAS scores a
   correct refusal as 0 ("noncommittal"). Prices and hours come from SQL, so judging them would
   measure the database, not the model.
4. **Real data fails closed.** OSM gives names, positions and cuisines, rarely hours or a veg tag, and
   never prices. The importer takes only explicit tags (`diet:vegetarian=only`, simple `opening_hours`)
   and never guesses from a name ("Udupi", "Bhavan"). So a budget query returns nothing until students
   add prices. That is the honest behaviour, and the UI says so ("₹ not known yet").
5. **Eval on synthetic, product on real.** The eval needs ground truth (hidden profiles), which only
   the synthetic set has. Keeping it in `data/demo/` keeps results reproducible while the live app
   uses OSM.
6. **OpenStreetMap, not scraping.** ODbL open data, attribution on the page and in the dialog, snapshot
   saved so imports don't hit the public Overpass servers again.

## Fixes applied after the first run
| Problem (how it was found) | Fix | File |
|---|---|---|
| `meal` never parsed (eval: 0/30) | `extract_meal` rule overrides the LLM | `agent/rules.py`, `nodes/understand.py` |
| Every-meal hours passed any meal filter (canteen open till 18:00 shown for dinner) | hours labelled "all" must overlap the meal's window | `core/timeutils.py`, `retrieval/place_search.py` |
| Extra tools nobody asked for (eval: all tool mismatches) | `repair_plan` keeps an action only if the message asks for it | `nodes/understand.py` |
| "Egg-friendly" not parsed (eval: q10) | wider egg rule; "don't eat eggs" stays veg | `agent/rules.py` |
| Dish ignored: "biryani" returned the nearest places (live, real data) | soft dish ranking from name, menu, reviews and OSM cuisine; never excludes | `core/dishes.py`, `retrieval/place_search.py` |
| OSM listing turned into a fake hygiene complaint (live) | OSM listings kept out of opinion evidence; "no evidence" notes dropped | `nodes/search.py`, `nodes/synthesize.py` |
| "In short" crashed when no price was known (live, HTTP 500) | no "cheapest" claim without a price | `agent/render.py` |
| Parse hang, 300 s on q06/q22 (eval). A regression: the rule-only `dishes` field was in the model's schema and the model looped on it | field hidden from the schema; per-task output-token cap; fail fast when cut off | `agent/state.py`, `agent/llm.py` |

## Known gaps (not applied)
- **P@3 ties the baseline; that is the ceiling for distance ordering.** Next: quality-aware ranking
  from review sentiment on the user's priorities.
- Self-correction never fired on this query set. Add sparse-area or rare-priority queries.
- The API's single agent lock makes `/places/search` (Explore) wait while an answer is generated.
- Real data has no prices, few hours and no Jain tags, so budget, meal and Jain questions return few
  or no places. The "Add a menu" tab was removed from the UI at the user's request; the menu API and
  the CSV importer remain.
- `app/modules/` registry (design invariant 6) still not built.

## Run it (PowerShell)
```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m scripts.seed_db --regen --demo
.\.venv\Scripts\python.exe -m scripts.ingest --demo
.\.venv\Scripts\python.exe -m eval.run_eval
.\.venv\Scripts\python.exe -m eval.ragas_eval eval\runs\<run>
.\.venv\Scripts\python.exe -m eval.ragas_eval eval\runs\<run> --judge gemma3:4b
.\.venv\Scripts\python.exe -m eval.report eval\runs\<run>
.\.venv\Scripts\python.exe -m scripts.import_osm --from-file data\osm\christ_central.json --replace
.\.venv\Scripts\python.exe -m scripts.ingest
.\.venv\Scripts\python.exe -m uvicorn app.api.main:app --host 127.0.0.1 --port 8010
```

## Interview notes
- "Zero hard-constraint violations in 121 recommendations, because the LLM never decides diet,
  budget or hours. SQL filters do, and a guard re-checks every place."
- "My agent first lost to a nearest-3 baseline on precision (0.66 vs 0.71). The eval pointed at the meal:
  never parsed, then wrongly matched by every-meal hours. After both fixes it ties the baseline, which
  is the ceiling for distance ordering, so the next gain has to come from quality-aware ranking."
- "A live run on real data caught what the synthetic eval couldn't: a map listing turned into a fake
  hygiene complaint. Now listings are facts, not opinions."
- "Two RAGAS judges disagreed by 0.3 on answer relevancy. One judge penalised honest caveats as
  noncommittal, so I report judge-dependent metrics with that caveat."
- "Real data comes from OpenStreetMap with no guessing: unknown price means the place is excluded from
  budget queries, not assumed cheap."
