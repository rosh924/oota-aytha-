# CLAUDE.md — Oota Aytha? (Campus Food & Mess Finder, Agentic RAG)

Product name **Oota Aytha?** (Kannada ಊಟ ಆಯ್ತಾ? = "Have you eaten?"). Focus: S.G. Palya and around, for CHRIST
University (Central Campus) students. The *product* is S.G. Palya-focused (copy, map, quick picks); the *core*
stays campus/area-agnostic (campuses table, `default_campus`, no area hard-coded in agent/retrieval code).

Assistant that helps university students (starting with CHRIST University Central Campus, Bengaluru)
find restaurants, messes, tiffin services and canteens. LangGraph agent + hybrid RAG over reviews/tips/menus,
with hard constraints (diet, budget, hours) enforced in code. Full design: `docs/phase0_design.md`.

## Workflow rules
- Build **one phase at a time** (phases 0–6 in the design doc). After each phase: run tests, then STOP with a
  summary, exact run commands, and short interview-ready notes on design decisions. Wait for "continue".
- Do not `git commit` / push unless the user asks.
- Flag library/API changes or surprises instead of silently working around them. Offer recommended defaults as options.
- Report negative eval results honestly.

## Environment (Windows, PowerShell)
- Python **3.11** venv at `.venv` (system `python` is 3.14 — do not use it for this project).
  Create it with the **stdlib venv**: `py -V:Astral/CPython3.11.16 -m venv .venv`. Do NOT use `uv venv`:
  current uv writes a new venv launcher `python.exe` that Smart App Control blocks.
- In tool calls, run the venv interpreter directly: `.\.venv\Scripts\python.exe -m <module>` (this launcher is allowed).
- Device Guard / Smart App Control blocks executables inside venvs. **Always module form:**
  `python -m pip install ...`, `python -m pytest`, `python -m uvicorn app.api.main:app --host 127.0.0.1 --port 8010`.
  Never instruct running `.venv\Scripts\*.exe`.
- New native wheels can be blocked ("Application Control policy has blocked this file"): test the import right
  after installing; if blocked, pin an older release in `constraints-windows.txt` and install with `-c constraints-windows.txt`.
- All commands in docs/README must be PowerShell-compatible (no `&&`, no `export`; use `$env:VAR = "x"`).
- Ollama runs locally. Models: chat `qwen2.5:7b` (configurable), embeddings `nomic-embed-text`.
- Tesseract is not installed → OCR uses easyocr.

## Architecture invariants (do not break)
1. **Hard constraints are enforced by code, never by the LLM.** Diet/budget/hours are SQL filters in
   `search_places`, and `constraint_guard` re-checks every recommended place before output. Hard constraints are never relaxed.
2. **Facts from SQLite, opinions from RAG.** Retrieval is always scoped to place IDs that passed
   `retrieval.place_search.search_places`. Only constraints in `SOFT_CONSTRAINTS` (distance) may be relaxed.
   Retrieval changes must be justified by `eval/retrieval_bench.py` numbers, not intuition.
3. **Every answer cites sources** using stable `cite_id`s (`R…` review, `T…` tip, `M…` menu text). Uncited or
   unknown-ID claims are removed by `citation_check`.
4. **Bounded loops:** ≤2 reformulations and ≤2 soft relaxations per sub-task; relaxations are stated in the answer.
5. **SQLite is the source of truth.** Qdrant and the BM25 index are derived and can be rebuilt (`scripts/ingest.py`).
6. **Modules are pluggable** via `app/modules/` registry (`food` now, `pg` later). Agent/retrieval/memory code must not
   hard-code food-specific logic outside the food module.
7. **Synthetic data is marked** `synthetic=True` and lives only in `app/data/seed/`. Never scrape Zomato/Swiggy/etc.
   **Live data = OpenStreetMap** (`app/data/importers/osm.py`, Overpass, ODbL: always show "© OpenStreetMap
   contributors"). Take only explicit OSM facts (`diet:vegetarian=only`, simple `opening_hours`); never infer diet,
   price or hours from a name/cuisine. Unknowns stay NULL and fail closed in `search_places` (so budget queries
   return nothing until students add prices). The synthetic demo set lives in `data/demo/` and is what the eval
   uses (`Settings.demo()`); the live `data/food.db` + `data/qdrant` hold the OSM places.
8. `draft_message` only drafts text + a wa.me link; nothing is ever sent automatically. Calendar is a stub (.ics).
9. **LLM output never sets a hard constraint alone.** `agent/rules.py` regexes override the LLM on diet/budget/
   time/monthly price; `repair_plan` re-applies any hard constraint a plan tries to drop (except scoping a mess
   sub-task when a food sub-task owns the constraint). Facts in answers (price/hours/distance) are rendered by code.
10. Self-correction signals are deterministic (`grade` node): candidate count + soft near misses -> relax;
   evidence coverage of priority topics -> reformulate. Don't replace them with "ask the LLM if it's good".
11. Every graph change needs a ScriptedLLM test (`tests/agent_helpers.py`); live-model tests are `@pytest.mark.ollama`.

## Code conventions
- Python 3.11, full type hints, Pydantic v2 models for all tool inputs/outputs and API schemas.
- Google-style docstrings on public functions; one responsibility per module; aim for files < ~250 lines.
- Config only via `app/config.py` (pydantic-settings, `.env`); no hard-coded paths, model names or keys.
- Shared types live in `app/core/`; `tools/` must not import from `agent/`.
- Logging via `logging` (JSON formatter); every agent node/tool call emits a `TraceEvent` to `logs/traces/<session>.jsonl`.
- LLM outputs that drive control flow are parsed into Pydantic models (JSON mode), with one repair retry then a safe fallback.
- Time handling: `opening_hours` with `closes < opens` means the place closes after midnight; use `core.timeutils.is_open_at()`.
- Pure text/domain logic shared by data and retrieval (aspect tagging, geo, time) lives in `app/core/`.
- The seed JSON is generated: edit `app/data/seed/generate.py`, then `python -m scripts.seed_db --regen`
  (a test fails if the JSON and generator disagree). Hidden `_profile` / `_scenario` keys are eval ground truth.

## Common commands
```powershell
.\.venv\Scripts\python.exe -m scripts.seed_db                # fresh live DB (schema + campus + seed)
.\.venv\Scripts\python.exe -m scripts.import_osm --from-file data/osm/christ_central.json --replace   # live = real OSM places (omit --from-file to refetch)
.\.venv\Scripts\python.exe -m scripts.seed_db --demo         # synthetic demo DB in data/demo (eval, benchmarks); add --regen after editing generate.py
.\.venv\Scripts\python.exe -m scripts.ingest --demo          # demo Qdrant
.\.venv\Scripts\python.exe -m scripts.verify_data [--demo]   # live checks, or the demo scenario checks
.\.venv\Scripts\python.exe -m scripts.import_csv responses.csv --dry-run
.\.venv\Scripts\python.exe -m scripts.ingest            # rebuild Qdrant (add --backend fake offline)
.\.venv\Scripts\python.exe -m scripts.query_cli "is it clean" --diet jain --budget 100 --open-at 21:30 --boost hygiene --by-place
.\.venv\Scripts\python.exe -m eval.retrieval_bench     # BM25 vs dense vs hybrid -> eval/retrieval_bench.md
.\.venv\Scripts\python.exe -m scripts.chat_cli "<question>" --user demo   # agent + trace
.\.venv\Scripts\python.exe -m pytest -q                 # offline; add -m ollama for live-model tests
.\.venv\Scripts\python.exe -m uvicorn app.api.main:app --host 127.0.0.1 --port 8010   # web app at /, API at /api, docs at /docs
.\.venv\Scripts\python.exe -m pip install -r requirements-ocr.txt -c constraints-windows.txt   # optional menu OCR (CPU torch)
```
- Distances: haversine in `core.geo`; OpenRouteService only if `ORS_API_KEY` is set.
- Web UI (`web/`): plain HTML/CSS/ES-module JS, no build step, Leaflet from CDN. Insert user/review text only via
  `textContent` (the `h()`/`fill()` helpers), never `innerHTML`. The API serialises agent access with one lock
  (`api/service.py`); embedded Qdrant is locked by the running server, so stop it before `scripts.ingest`.
- `app/modules/` (pluggable module registry from the design) is NOT built yet; food logic is not isolated.
- README.md is the user-facing doc (setup, usage, eval results); keep its commands verified against a fresh
  setup (FF_DB_PATH / FF_QDRANT_PATH / FF_DEMO_DIR pointed at a temp dir) when changing scripts.
- The "Add a menu" UI tab was removed at the user's request; the menu API and CSV importer remain.

## Testing
- `python -m pytest` must pass before a phase is called done.
- Unit tests use a temp SQLite DB and fake embeddings/LLM (no Ollama needed); tests that need Ollama are marked
  `@pytest.mark.ollama` and skipped when it's not reachable.
- Required test coverage: constraint filters (Jain ≠ veg, midnight hours, budget edges), CSV importer, RRF fusion,
  constraint_guard, citation_check, cost_compare.

## Layout
`app/{config.py, core, agent, tools, retrieval, data, memory, api}`, `web/` (static UI), `scripts/`, `eval/`, `tests/`,
`docs/`, runtime data in `data/` and `logs/` (gitignored).
