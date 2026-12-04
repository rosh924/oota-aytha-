# Oota Aytha? ಊಟ ಆಯ್ತಾ?

**"Have you eaten?"** A local, agentic RAG assistant that helps CHRIST University (Central Campus)
students find food around S.G. Palya, Bengaluru: restaurants, cafés, canteens and messes.

Ask in plain words ("biryani near S.G. Palya", "Jain dinner under ₹100 open after 9:30 pm, hygiene
matters") and get a short list of real places, each with the reasons it fits and the reviews it is
based on.

- **Real places:** 359 places within 2 km of campus, from OpenStreetMap (open data, nothing scraped).
- **Rules enforced in code, not by the LLM:** diet, budget and opening hours are SQL/Python filters.
  A guard re-checks every recommendation, so the model cannot talk a non-Jain kitchen into a Jain answer.
- **Every opinion is cited:** notes link to the review or tip they come from, and uncited claims are removed.
- **Fully local:** Ollama (`qwen2.5:7b` plus `nomic-embed-text`), SQLite and embedded Qdrant. No API keys needed.
- **Evaluated honestly:** 30 labelled queries, an independent rule checker, a trivial baseline and
  RAGAS with two judges. The negative results are reported too (see [Evaluation](#evaluation)).

---

## Contents
- [How it works](#how-it-works)
- [Data](#data)
- [Setup (Windows, PowerShell)](#setup-windows-powershell)
- [Using it](#using-it)
- [Evaluation](#evaluation)
- [Project layout](#project-layout)
- [Design decisions](#design-decisions)
- [Limitations and next steps](#limitations-and-next-steps)
- [Troubleshooting](#troubleshooting)
- [Attribution](#attribution)

---

## How it works

```mermaid
flowchart LR
    U[Student] --> W[Web app<br/>static HTML/JS] --> API[FastAPI]
    API --> G

    subgraph G[LangGraph agent]
        P[parse needs<br/>LLM + regex rules] --> M[load saved<br/>preferences] --> PL[plan sub-tasks<br/>+ repair]
        PL --> S[search_places<br/>hard filters in code]
        S --> R[retrieve reviews<br/>BM25 + dense, RRF]
        R --> GR{grade}
        GR -- too few places --> RX[relax distance only] --> S
        GR -- evidence gaps --> RF[reformulate query] --> R
        GR -- ok --> SY[synthesize<br/>one LLM call per place] --> GU[guard<br/>re-check rules + citations]
        GU --> A[actions: cost compare,<br/>WhatsApp draft, checklist] --> OUT[answer]
    end

    S --> DB[(SQLite<br/>places, hours, menus,<br/>plans, documents)]
    R --> Q[(Qdrant embedded<br/>+ in-memory BM25)]
    P & SY --> O[Ollama<br/>qwen2.5:7b]
    Q --- E[nomic-embed-text]
```

**One question, step by step** ("Dosa for breakfast near campus"):

1. **Parse.** The LLM extracts needs. Regex rules extract the hard fields (diet, budget, time, meal)
   and the dish, and *override* the LLM when the two disagree. Result: meal = breakfast, dish = dosa.
2. **Remember.** Saved preferences from earlier chats (for example "I'm Jain") are applied.
3. **Plan.** The LLM picks sub-tasks (food, monthly mess) and extra actions. `repair_plan` then
   deterministically re-adds dropped hard constraints and removes actions nobody asked for.
4. **Filter (code).** Every place is checked for diet, budget, opening hours and the meal window,
   and only places that pass go on to the next step. Unknown price, hours or diet means *excluded*, never guessed.
5. **Rank.** Places whose name, menu, reviews or map listing mention the dish come first (here a
   "south indian" Udupi place), then the nearest.
6. **Retrieve.** Hybrid search over student reviews, tips and menu text, scoped to those places only.
7. **Self-correct (deterministic signals).** With too few candidates, only the distance is widened,
   and the answer says so. With missing evidence on your priorities, the query is reformulated.
8. **Synthesize and guard.** One small LLM call per place writes aspect notes ("Hygiene: …") that
   must cite evidence ids. The guard drops invalid citations and "no evidence" notes, and re-runs
   the hard filters. Price, hours and distance are rendered by code, never written by the LLM.

The live graph (generated from code) is in [`docs/agent_graph.md`](docs/agent_graph.md). The full
design is in [`docs/phase0_design.md`](docs/phase0_design.md).

---

## Data

| Dataset | Where | Used by | What it has |
|---|---|---|---|
| **Live: OpenStreetMap** | `data/food.db`, `data/qdrant` | the web app and CLIs | 359 real places within 2 km: name, position, type, often cuisine; 29 with simple opening hours, 11 with a veg-only tag, **0 prices**, no reviews |
| **Demo: synthetic** | `data/demo/` | the evaluation and benchmarks | 40 generated places with menus, plans, 306 reviews/tips and hidden ground-truth labels, all marked `synthetic` |
| OSM snapshot | `data/osm/christ_central.json` | the import script | the raw Overpass response, so setup works offline |

The OpenStreetMap importer takes **only explicit facts**: `diet:vegetarian=only` becomes veg-only, and
simple `opening_hours` values are used. It never infers a diet from a name like "Udupi" or a price from
anything. Because unknowns fail closed, a budget or Jain question on the live data currently returns
"nothing fits", plus the closest places and the one rule each fails. Prices and reviews have to come
from students: a Google Form CSV import is included (`scripts/import_csv.py`), and the API accepts menus
(`POST /api/places/{id}/menu`).

Zomato, Swiggy and Google Maps are **not** scraped.

---

## Setup (Windows, PowerShell)

### Prerequisites
- **Python 3.11** (the project pins `>=3.11,<3.12`).
- **[Ollama](https://ollama.com)** running locally, with two models:

```powershell
ollama pull qwen2.5:7b
```
```powershell
ollama pull nomic-embed-text
```

### 1. Create the virtual environment
With a python.org install of 3.11:
```powershell
py -3.11 -m venv .venv
```
If `py -0` lists 3.11 under another tag (for example an Astral/uv-managed install), use that tag:
```powershell
py -V:Astral/CPython3.11.16 -m venv .venv
```

> **Smart App Control / Device Guard:** on locked-down Windows machines, executables inside a venv
> (`pip.exe`, `uvicorn.exe`, …) are blocked. Every command below therefore uses **module form**
> through the venv's interpreter: `.\.venv\Scripts\python.exe -m <module>`. Don't create the venv
> with `uv venv`; its launcher is blocked too.

### 2. Install dependencies
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -c constraints-windows.txt
```
`constraints-windows.txt` pins native wheels to releases that Smart App Control allows (not needed
on Linux or macOS). Optional menu OCR (large: CPU torch plus easyocr):
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-ocr.txt -c constraints-windows.txt
```

### 3. Configure (optional)
All settings have defaults. To change them, copy the example and edit it:
```powershell
Copy-Item .env.example .env
```
Settings use the prefix `FF_`, for example `FF_CHAT_MODEL=qwen2.5:7b`. `FF_ORS_API_KEY` enables
OpenRouteService walking times; without it, distances are straight-line (haversine).

### 4. Build the data
The live database starts from the seed (which also loads the campus table), then OpenStreetMap
places replace the synthetic ones:
```powershell
.\.venv\Scripts\python.exe -m scripts.seed_db
```
```powershell
.\.venv\Scripts\python.exe -m scripts.import_osm --from-file data\osm\christ_central.json --replace
```
```powershell
.\.venv\Scripts\python.exe -m scripts.ingest
```
To fetch fresh data from OpenStreetMap instead of the saved snapshot, drop `--from-file …`. The
public Overpass servers are sometimes busy, and the script retries with backoff.

The demo dataset (needed only for the evaluation and benchmarks):
```powershell
.\.venv\Scripts\python.exe -m scripts.seed_db --demo
```
```powershell
.\.venv\Scripts\python.exe -m scripts.ingest --demo
```

Check both:
```powershell
.\.venv\Scripts\python.exe -m scripts.verify_data
```
```powershell
.\.venv\Scripts\python.exe -m scripts.verify_data --demo
```

### 5. Run
```powershell
.\.venv\Scripts\python.exe -m uvicorn app.api.main:app --host 127.0.0.1 --port 8010
```
Open http://127.0.0.1:8010. The API docs are at http://127.0.0.1:8010/docs.

### 6. Test
```powershell
.\.venv\Scripts\python.exe -m pytest -q
```
164 tests run offline: they use a temporary SQLite DB, fake embeddings and a scripted LLM. Tests
that need a live Ollama are marked `ollama` and are skipped if it isn't running. Run them with:
```powershell
.\.venv\Scripts\python.exe -m pytest -q -m ollama
```

---

## Using it

### Web app
- **Ask:** type a question, or tap a craving card or dish chip. While the answer streams in, a thali
  "loader" fills in as the agent moves through its steps. The answer shows place cards (walk time,
  open-now badge, known facts, cited notes), a map and an "In short" line.
- **Explore:** every place on the map with diet, meal, type and area filters, "open now" and sorting.
  This uses the same hard-constraint search as the agent, with no LLM.
- **My plate:** places saved with ♥, compared side by side (kept in your browser).

Answers take about 15 seconds on a 7B model running locally.

### Command line
```powershell
.\.venv\Scripts\python.exe -m scripts.chat_cli "Biryani near S.G. Palya" --user demo
```
Prints the answer and the trace (every node, tool call and decision; also saved to `logs/traces/`).
```powershell
.\.venv\Scripts\python.exe -m scripts.query_cli "is it clean" --open-at 21:30 --boost hygiene --by-place
```
Runs hard filters plus hybrid retrieval with no LLM.
```powershell
.\.venv\Scripts\python.exe -m scripts.import_csv tests\fixtures\gform_sample.csv --dry-run
```
Previews a Google Form export (prices, menus, reviews). Drop `--dry-run` to import, then re-run
`scripts.ingest` with the web server stopped (embedded Qdrant allows one process at a time).

### API (selection)
| Method | Path | Purpose |
|---|---|---|
| POST | `/api/ask/stream` | NDJSON stream of trace events, then the answer |
| POST | `/api/ask` | the full answer in one response |
| POST | `/api/places/search` | the hard-constraint search (no LLM) |
| GET | `/api/places/{id}` | hours, menu, plans and documents with citation ids |
| POST | `/api/places/{id}/menu` | add a reviewed menu (indexed immediately) |
| GET, DELETE | `/api/profile/{user}` | view or forget saved preferences |
| GET | `/api/health` | Ollama status, counts, index metadata |

---

## Evaluation

Everything below runs on the **synthetic demo dataset**, because it has hidden ground truth (which
places are actually good). It is not run on the live data.

```powershell
.\.venv\Scripts\python.exe -m eval.run_eval
```
```powershell
.\.venv\Scripts\python.exe -m eval.ragas_eval eval\runs\<run>
```
```powershell
.\.venv\Scripts\python.exe -m eval.ragas_eval eval\runs\<run> --judge gemma3:4b
```
```powershell
.\.venv\Scripts\python.exe -m eval.report eval\runs\<run>
```
```powershell
.\.venv\Scripts\python.exe -m eval.retrieval_bench
```
`run_eval` asks 30 labelled queries: simple, multi-part, diet traps, late night, impossible,
mess-vs-eating-out and memory follow-ups. The scores come from an **independent checker** that does not
reuse the app's filter code. Results: [`eval/report.md`](eval/report.md); analysis:
[`eval/findings.md`](eval/findings.md).

| Metric | First run | After fixes |
|---|---|---|
| Hard-constraint violations (independent checker) | 0 / 121 | **0 / 121** |
| Impossible requests refused, no false "nothing fits" | 100 % | 100 % |
| Precision@3 vs "3 nearest valid places" baseline (0.712) | 0.66 ❌ | **0.712** (tie) |
| Places shown outside the asked meal's hours | 9 | **0** |
| Tool choice exact (after `repair_plan`) | 70 % | **100 %** |
| Diet parsed correctly | 96.7 % | 100 % |
| Memory follow-ups / citation validity | 100 % / 100 % | 100 % / 100 % |
| RAGAS faithfulness, judge qwen2.5:7b / gemma3:4b | 0.899 / 0.992 | 0.900 / 0.958 |
| RAGAS answer relevancy, judge qwen2.5:7b / gemma3:4b | 0.549 / 0.233 | 0.585 / 0.321 |
| Latency p50 / p95 / max | 16 s / 43 s / 322 s | 16.7 s / 37 s / 39 s |

What the numbers say:
- **The guarantees enforced in code held on every query.** The parts left to the LLM were weaker
  and were found by the eval, not by guessing.
- **The agent first lost to a trivial baseline.** The cause was the meal: never parsed, then wrongly
  matched by "open all day" hours. After both fixes it **ties** the baseline, which is the ceiling for
  ordering by distance. Beating it needs quality-aware ranking.
- **LLM-judged scores depend on the judge.** gemma3:4b scores many correct but cautious answers
  ("hours not known") as "noncommittal" = 0, which is why its answer relevancy is only 0.24–0.32.
  On the answers it does score, it agrees with qwen (about 0.55). The hard metrics are the ones to trust.
- **A fix caused a regression, and the eval caught it.** Adding a rule-only `dishes` field also
  exposed it to the model, which looped on it until a 300 s timeout (p95 304 s). With the field
  hidden from the schema and an output-token cap on every LLM call, the slowest answer is 39 s.

Retrieval benchmark ([`eval/retrieval_bench.md`](eval/retrieval_bench.md)), 13 paraphrased queries
over 306 chunks, nDCG@10: BM25 0.731 · dense 0.785 · **hybrid RRF 0.825** (the default).

---

## Project layout
```
app/
  config.py        settings (.env, prefix FF_)
  core/            shared types and pure logic: enums, models, geo, time and meal windows, aspects, dishes
  agent/           LangGraph graph, state, prompts, rules (regex hard-field extraction), render, trace
    nodes/         understand (parse, profile, plan + repair), search (filter, retrieve, grade,
                   relax, reformulate), synthesize (+ guard), act (actions, respond)
  tools/           cost_compare, outreach (WhatsApp draft, checklist, .ics), commute (haversine / ORS)
  retrieval/       place_search (hard filters), bm25, embeddings, vector_store, hybrid (RRF), indexer
  data/            schema.sql, db, repository, importers (osm, gform_csv, menu_ocr), seed generator
  memory/          saved user preferences
  api/             FastAPI app: web UI at /, API at /api
web/               index.html, styles.css, js/ (ES modules, no build step)
scripts/           seed_db, import_osm, import_csv, ingest, verify_data, query_cli, chat_cli
eval/              queries.json, run_eval, checks (independent), metrics, ragas_eval, report, retrieval_bench
tests/             offline unit and graph tests (ScriptedLLM), live tests marked `ollama`
docs/              design (phase 0), per-phase notes, agent graph
data/              runtime data (rebuilt by the scripts); data/osm/ snapshot is kept
```

---

## Design decisions
1. **Plan-and-execute graph, not a free ReAct loop.** The steps are fixed and traceable, the loops are
   bounded (at most 2 reformulations and 2 relaxations), and self-correction is triggered by
   deterministic signals (candidate count, evidence coverage), not by asking the LLM "is this good?".
2. **Facts from SQL, opinions from RAG.** Retrieval only runs over places that already passed the
   hard filters, so a review that *says* "Jain food available" can't smuggle in an untagged place.
3. **The LLM never sets a hard constraint alone.** Regex rules override it on diet, budget, time and
   meal. An LLM-only value is kept only if the message contains evidence for it.
4. **Unknown means excluded.** A missing price, hour or diet tag fails the filter instead of being
   guessed. That's why real data gives honest "nothing fits" answers until students add details.
5. **Per-place synthesis.** One small LLM call per place, shown only that place's evidence, makes
   cross-place citation mix-ups impossible by construction.
6. **Hybrid retrieval chosen by benchmark** (RRF of BM25 with food synonyms and nomic embeddings),
   not by intuition. Adding a "place – type" header to chunks *lowered* nDCG, so it is off.
7. **Custom web UI over Streamlit:** one process, no Node toolchain, and structured JSON rendered
   as cards. User and review text is only ever inserted with `textContent`.

---

## Limitations and next steps
- **Ranking ties the nearest-3 baseline.** Next: rank by review sentiment on the user's priorities.
- **Sparse real data:** no prices, few opening hours, no Jain tags. Budget, meal and Jain questions return
  few or no places until menus and reviews are added.
- **One request at a time:** the API serialises the agent behind one lock, so Explore waits while
  an answer is generated.
- **Self-correction never fired** on the eval set. It is covered by unit tests; it needs sparse-area queries.
- **The pluggable module registry** (`app/modules/`, for a future PG/hostel module) from the design is
  not built yet; food logic is not isolated.

---

## Troubleshooting
| Symptom | Fix |
|---|---|
| "An Application Control policy has blocked this file" when importing a package | Pin an older release in `constraints-windows.txt` and reinstall with `-c constraints-windows.txt`. |
| `scripts.ingest` fails with a lock or "already accessed" error | Stop the web server first: embedded Qdrant allows one process. |
| Overpass "too busy" / HTTP 502 / 504 during `import_osm` | The script retries; or use `--from-file data\osm\christ_central.json`. |
| Every answer is "nothing fits" | Your user may have a saved diet (for example Jain). Check with `GET /api/profile/<user>` and clear it with `DELETE /api/profile/<user>` (or `scripts.chat_cli --reset-profile`). |
| Health shows "Ollama not reachable" | Start Ollama and pull both models (see the prerequisites). |
| Answers are slow | It's a local 7B model; the first answer also loads it into memory. |

---

## Attribution
- Place data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), available under
  the Open Database License (ODbL). Map tiles © OpenStreetMap.
- Synthetic demo data (places, reviews, phone numbers) is generated and marked `synthetic`; it
  describes no real business.
- Built with LangGraph, FastAPI, Qdrant, rank_bm25, Ollama, Leaflet and ragas.
