# Phase 0 — Design: Campus Food & Mess Finder (Agentic RAG)

> Later decisions: product renamed **Oota Aytha?** with an S.G. Palya focus (Phase 4); web UI is a custom
> HTML/JS app instead of Streamlit (Phase 4); RAGAS via the real `ragas` package (Phase 5).

Status: **DRAFT, awaiting approval**. No code is written until this is approved.

---

## 1. Guiding principles (the "why" you defend in interviews)

| # | Principle | Consequence in the design |
|---|-----------|---------------------------|
| P1 | **Hard constraints are enforced by code, never by the LLM.** | Diet / budget / hours are SQL `WHERE` filters *before* retrieval, and a deterministic `constraint_guard` node re-checks every candidate *after* synthesis. The LLM can only talk about place IDs that passed the guard. This is what makes a **0 % violation rate** achievable with a 7B model. |
| P2 | **Structured data answers "which", RAG answers "how good".** | SQLite holds facts (price, hours, diet tags, lat/lon). Qdrant + BM25 hold opinions (reviews, tips, menus). Filtering on facts and then retrieving opinions *scoped to the surviving place IDs* avoids the classic RAG failure of recommending a place because a review *mentions* "Jain". |
| P3 | **Small local models get a structured plan, not a free-form ReAct loop.** | 7B models are unreliable at multi-step free tool calling. The LLM emits a **typed JSON plan** (validated with Pydantic); the graph executes tools deterministically per sub-task. Tool choice is still the LLM's decision (and is measured), but the control flow is a LangGraph state machine with bounded loops. |
| P4 | **Every claim is traceable.** | Every chunk has a stable citation ID (`R123`, `M45`, `T7`). The synthesizer must cite IDs; a `citation_check` node drops/flags sentences with unknown or missing citations. |
| P5 | **Pluggable domain modules.** | `food` is the first module. A module = schema extension + tools + filter builder + prompt snippets, registered in a `ModuleRegistry`. A later `pg` (PG/hostel) module reuses the agent, retrieval and memory unchanged. |
| P6 | **Local, free, reproducible.** | Ollama + Qdrant embedded + SQLite. Synthetic data is generated from a fixed seed. No scraping. |

---

## 2. Architecture

```mermaid
flowchart LR
    subgraph UI["UI layer"]
        ST[Streamlit app<br/>chat + folium map + cards + trace]
    end

    subgraph API["FastAPI"]
        R1[/POST /chat/]
        R2[/GET /places, /places/:id/]
        R3[/POST /ingest/csv/]
        R4[/GET,PUT /profile/:user/]
    end

    subgraph AGENT["LangGraph agent"]
        G[StateGraph<br/>parse → plan → search → retrieve → grade<br/>→ reformulate/relax → synthesize → guard → act]
        TR[Trace logger<br/>JSONL per run]
    end

    subgraph TOOLS["Tools (module registry)"]
        T1[search_places]
        T2[retrieve_evidence]
        T3[cost_compare]
        T4[commute_time]
        T5[draft_message]
        T6[visit_checklist]
        T7[schedule_visit stub]
    end

    subgraph RET["Retrieval"]
        H[Hybrid retriever<br/>BM25 + dense → RRF]
        RR[optional reranker<br/>bge-reranker / LLM-free]
    end

    subgraph DATA["Storage"]
        SQL[(SQLite<br/>places, menus, plans,<br/>reviews, profiles)]
        QD[(Qdrant embedded<br/>chunks + payload)]
        BM[(BM25 index<br/>in-memory, built from SQLite)]
    end

    subgraph LLM["Ollama (local)"]
        L1[chat: qwen2.5:7b<br/>configurable]
        L2[embed: nomic-embed-text]
    end

    subgraph INGEST["Ingestion"]
        CSV[Google Form CSV importer]
        SEED[Synthetic seed generator]
        OCR[Menu OCR - easyocr, phase 4]
    end

    ST --> API --> AGENT
    G --> TOOLS
    G --> L1
    G --> TR
    T1 --> SQL
    T2 --> H --> QD & BM
    H --> RR
    T4 -.optional.-> ORS[OpenRouteService API]
    CSV & SEED & OCR --> SQL
    SQL -->|chunk + embed| QD
    QD --- L2
```

**Request flow (example query):** parse needs → load profile → plan 2 sub-tasks (`dinner_search`, `mess_search`) → for each: SQL filter (jain, ≤₹100, open at 21:30, within N km of CHRIST Central) → hybrid retrieval scoped to those place IDs with aspect boost on *hygiene* → grade evidence → (reformulate "no onion garlic"/"satvik" or relax radius if thin) → aspect-wise synthesis with citations → constraint guard → cost comparison mess vs eating out → offer WhatsApp draft + visit checklist → update profile.

---

## 3. Data schema (SQLite)

```mermaid
erDiagram
    campuses ||--o{ places : "nearest_campus"
    places ||--o{ menu_items : has
    places ||--o{ meal_plans : offers
    places ||--o{ documents : "reviews/tips/menus"
    places ||--o{ opening_hours : has
    user_profiles ||--o{ sessions : has

    campuses {
        TEXT id PK "christ_central"
        TEXT name
        REAL lat
        REAL lon
    }
    places {
        INTEGER id PK
        TEXT module "food (later: pg)"
        TEXT name
        TEXT type "restaurant|mess|tiffin|canteen|cafe"
        TEXT area "e.g. S.G. Palya"
        TEXT address
        REAL lat
        REAL lon
        TEXT nearest_campus FK
        REAL price_per_meal_min
        REAL price_per_meal_max
        TEXT diet_tags "JSON: veg_only, jain_available, egg, non_veg, satvik"
        TEXT contact_whatsapp "nullable, synthetic = fake"
        INTEGER hygiene_score "nullable, derived/aggregated"
        BOOLEAN synthetic
        TEXT source "seed|gform|manual"
        TEXT created_at
    }
    opening_hours {
        INTEGER place_id FK
        INTEGER weekday "0-6, NULL = every day"
        TEXT opens "HH:MM"
        TEXT closes "HH:MM; < opens => crosses midnight"
        TEXT meal "breakfast|lunch|dinner|all"
    }
    menu_items {
        INTEGER id PK
        INTEGER place_id FK
        TEXT name
        REAL price
        TEXT diet "veg|jain|egg|non_veg"
        TEXT meal
    }
    meal_plans {
        INTEGER id PK
        INTEGER place_id FK
        TEXT name "e.g. 2 meals/day"
        INTEGER meals_per_day
        REAL monthly_price
        TEXT diet
        TEXT notes
    }
    documents {
        INTEGER id PK
        TEXT cite_id "R12 | M4 | T7 (stable)"
        INTEGER place_id FK
        TEXT doc_type "review|tip|menu_text"
        TEXT text
        REAL rating "nullable 1-5"
        TEXT aspects "JSON tags: taste,hygiene,portion,value,service"
        TEXT sentiment "pos|neg|mixed"
        TEXT author_kind "student|senior|owner"
        TEXT created_at
        BOOLEAN synthetic
    }
    user_profiles {
        TEXT user_id PK
        TEXT json "diet, budget, campus, priorities, liked/disliked place ids"
        TEXT updated_at
    }
    sessions {
        TEXT id PK
        TEXT user_id FK
        TEXT trace_path
        TEXT created_at
    }
```

**Design notes**
- **Diet model.** `diet_tags` is at place level for filtering; `menu_items.diet` is at item level for evidence. Jain is *stricter* than veg (no onion/garlic/root vegetables), so the filter for `diet=jain` is `jain_available ∈ diet_tags`, never just `veg`. A `satvik` tag is a soft synonym used in query reformulation.
- **Hours crossing midnight** (e.g. 18:00–01:30) are stored as `closes < opens`; `is_open_at()` handles the wrap. This matters for "open after 9:30 PM".
- **Budget** filter uses `price_per_meal_min ≤ budget` for search, then menu-level evidence ("thali ₹90") for the answer.
- **Qdrant payload** mirrors filterable fields: `place_id, module, doc_type, aspects[], sentiment, rating, synthetic, campus`. Dense search runs with a `place_id IN [...]` filter from the SQL step.
- **BM25** is rebuilt in memory from `documents` at startup (corpus is small; < 1 s). Keeps one source of truth (SQLite).
- **Chunking.** Reviews are short → 1 review = 1 chunk (keeps citations exact). Tips / OCR'd menus longer than ~200 tokens are split on sentence boundaries with the same `place_id` and suffixed cite IDs (`T7.2`).
- **Aspect tags** at ingestion use a deterministic keyword lexicon (hygiene: "clean", "cockroach", "stomach", "dirty"...). Cheap, explainable, testable; an LLM tagger can be compared against it in eval.

**Google Form CSV → schema mapping** (importer validates with Pydantic, geocodes nothing automatically — lat/lon or a manual fix-up list):
`name, type, area, lat, lon | address, price_per_meal, monthly_plan_price, open_time, close_time, diet_options (multi-select), menu_photo_url, review` → `places` + `opening_hours` + `meal_plans` + `documents(review)`.

**Synthetic seed** (`app/data/seed/synthetic_places.json`, `synthetic=true`): ~40 places within ~3 km of CHRIST Central (12.9346 N, 77.6061 E) in S.G. Palya, Tavarekere, Adugodi, Dairy Circle, Koramangala 1st/4th Block, Lakkasandra, Wilson Garden, BTM 1st Stage. Mix: ~14 restaurants, ~10 messes, ~8 tiffin services, ~4 canteens, ~4 cafés. 4–8 reviews each, deliberately including: hygiene complaints, Jain-friendly, late-night, price-hike complaints, contradicting reviews, and a few "trap" places (e.g. review says "great Jain food" but place has no `jain_available` tag) to test P2. Generated from templates with a fixed random seed — no LLM, so it is reproducible.

---

## 4. Agent graph (LangGraph)

```mermaid
flowchart TD
    START([user message]) --> P[parse_needs<br/>LLM → NeedsSpec JSON]
    P --> M[load_profile<br/>merge saved prefs as defaults]
    M --> PL[plan<br/>LLM → list of SubTask + tool choices]
    PL --> LOOP{next subtask?}
    LOOP -- yes --> S[search_places<br/>SQL hard filters]
    S --> RV[retrieve_evidence<br/>hybrid RAG scoped to place_ids]
    RV --> GR{grade<br/>enough candidates<br/>and evidence?}
    GR -- "thin, attempts < 2" --> RF[reformulate<br/>synonyms: satvik, no onion garlic]
    RF --> RV
    GR -- "no candidates, attempts < 2" --> RX[relax_soft<br/>radius / rating / soft prefs<br/>records what was relaxed]
    RX --> S
    GR -- ok or exhausted --> SY[synthesize<br/>aspect-wise summary + cite IDs]
    SY --> CG[constraint_guard<br/>deterministic re-check<br/>+ citation_check]
    CG -- violation/uncited --> SY
    CG -- clean --> LOOP
    LOOP -- no --> ACT[actions<br/>cost_compare, draft_message,<br/>visit_checklist as planned]
    ACT --> UP[update_profile]
    UP --> OUT([final answer + citations + trace])
```

**State (`AgentState`, TypedDict):** `user_id, message, needs: NeedsSpec, profile, plan: list[SubTask], current_idx, candidates: dict[subtask, list[Place]], evidence: dict[place_id, list[Chunk]], attempts: dict[subtask, int], relaxations: list[str], drafts: list[SubtaskAnswer], actions: list[ActionResult], trace: list[TraceEvent], final: Answer`.

**`NeedsSpec` (Pydantic):**
```python
class NeedsSpec(BaseModel):
    diet: DietReq = "any"   # HARD: any | egg | veg | pure_veg | jain  (Phase 2: what the user CAN eat)
    budget_per_meal: float | None = None                            # HARD
    open_at: time | None = None                                     # HARD
    meal: Literal["breakfast", "lunch", "dinner", "any"] = "any"
    campus: str = "christ_central"
    max_distance_km: float = 2.0                                    # SOFT (relaxable)
    place_types: list[PlaceType] = []                               # e.g. ["mess"]
    priorities: list[Aspect] = []                                   # e.g. ["hygiene"]
    soft_prefs: list[str] = []                                      # "spicy", "home-style"
    wants_monthly_plan: bool = False
```

**Loop bounds:** max 2 reformulations + 2 relaxations per sub-task; synthesize↔guard retried once, after which offending candidates are dropped (never shown). Hard constraints are **never** relaxed — if nothing passes, the answer says so and suggests what the user could relax.

**Why not one ReAct agent?** Bounded, inspectable control flow; every loop exit is a known edge (good for traces and eval); and a 7B model only has to do three narrow LLM jobs (parse, plan, synthesize) instead of everything at once.

---

## 5. Tools (signatures)

All tools are plain typed Python functions wrapped as LangChain `StructuredTool`s, registered by module. Each returns a Pydantic model and logs a `TraceEvent`.

```python
def search_places(
    campus: str = "christ_central",
    diet: Diet = "any",
    budget_per_meal: float | None = None,
    open_at: time | None = None,
    place_types: list[PlaceType] | None = None,
    max_distance_km: float = 2.0,
    limit: int = 20,
) -> list[PlaceSummary]:
    """Hard-filter places in SQLite; returns id, name, type, distance_km, price range, hours, diet tags."""

def retrieve_evidence(
    query: str,
    place_ids: list[int],
    aspects: list[Aspect] | None = None,
    doc_types: list[DocType] | None = None,   # review | tip | menu_text
    k_per_place: int = 4,
) -> list[EvidenceChunk]:
    """Hybrid BM25 + dense (RRF, k=60) retrieval scoped to place_ids; each chunk has cite_id, text, score."""

def cost_compare(
    monthly_plan_price: float,
    meals_per_day: int,
    eating_out_price_per_meal: float,
    days_per_month: int = 26,
    skipped_meals_per_week: int = 0,
) -> CostComparison:
    """Monthly mess vs eating out: totals, per-meal effective cost, break-even meals/month."""

def commute_time(
    place_id: int,
    campus: str = "christ_central",
    mode: Literal["walk", "two_wheeler"] = "walk",
) -> CommuteEstimate:
    """Haversine distance + speed heuristic; uses OpenRouteService if ORS_API_KEY is set."""

def draft_message(
    place_id: int,
    intent: Literal["ask_availability", "ask_trial_meal", "ask_jain_options", "ask_plan_details"],
    user_context: str = "",
) -> MessageDraft:
    """Polite WhatsApp draft + wa.me link (no sending, ever). Text is templated + LLM polish."""

def visit_checklist(place_id: int, priorities: list[Aspect]) -> Checklist:
    """Things to check on a visit (kitchen cleanliness, water source, trial meal...), tailored to priorities."""

def schedule_visit(place_id: int, when: datetime) -> CalendarStub:
    """STUB: returns an .ics file payload; no external calendar integration yet."""

# memory (called by graph nodes, not exposed to the planner)
def get_profile(user_id: str) -> UserProfile: ...
def update_profile(user_id: str, patch: ProfilePatch) -> UserProfile: ...
```

The **planner** is shown the tool list (name + docstring + JSON schema) and returns `list[SubTask(kind, tool_calls)]`; the graph validates the plan (unknown tool → repair prompt once → fallback default plan). "Tool-choice accuracy" in eval = planner's chosen tool set vs labelled expected set.

---

## 6. Retrieval details

- **Dense:** `nomic-embed-text` via Ollama (uses `search_query:` / `search_document:` prefixes as the model expects). Fallback: `BAAI/bge-small-en-v1.5` via sentence-transformers (CPU torch is already installed in your env).
- **Sparse:** `rank_bm25.BM25Okapi` with simple tokenisation + a small Indian-food synonym map (e.g. *thali, meals, oota*; *jain, satvik, no onion garlic*).
- **Fusion:** Reciprocal Rank Fusion, `score = Σ 1/(60 + rank)`. Chosen over weighted score blending because BM25 and cosine scores are on incomparable scales — RRF needs no calibration.
- **Aspect boost:** if the user prioritises hygiene, chunks tagged `hygiene` get a separate retrieval pass so *negative* hygiene reviews surface (a pure similarity search on "clean hygienic place" tends to return only positive ones).
- **Reranker (optional, Phase 2 stretch):** `bge-reranker-base` cross-encoder; only enabled if eval shows a precision@3 gain worth the latency.

---

## 7. Memory

`user_profiles` row with JSON: `diet, budget_per_meal, campus, priorities, disliked_place_ids, liked_place_ids, last_seen`. Saved preferences are **defaults**, not overrides: the current message always wins, and the answer states which saved prefs were applied ("Using your saved preference: Jain"). Updated only from explicit statements ("I'm Jain", "I didn't like X"), not inferred guesses.

---

## 8. Observability (for demos)

Every node and tool call appends a `TraceEvent{ts, node, tool, args, result_summary, latency_ms, reasoning_summary}`; written to `logs/traces/<session>.jsonl` and returned by the API. Streamlit shows it as an expandable "Agent trace" timeline. Structured logging via `logging` + JSON formatter.

---

## 9. Evaluation plan (Phase 5 preview)

| Metric | How |
|--------|-----|
| Constraint-violation rate (target 0 %) | Deterministic re-check of every recommended place against the labelled hard constraints |
| Precision@3 | Labelled relevant place IDs per query |
| Tool-choice accuracy | Planner tool set vs expected tool set (exact + Jaccard) |
| Faithfulness, answer relevancy | RAGAS, judge = local Ollama model (note: noisy with 7B judges; report with that caveat) |
| Citation validity | % of answer sentences with ≥1 valid cite ID that is in retrieved context |
| Self-correction | % of "thin" queries where reformulate/relax raised recall |

30 queries across categories: simple, multi-part, Jain/diet traps, late-night, impossible (no valid answer → must refuse gracefully), mess-vs-eating-out, follow-ups using memory.

---

## 10. Project layout

```
food-finder/
  app/
    config.py               # pydantic-settings (reads .env)
    core/                   # shared types: enums, Pydantic models, geo, time utils
    modules/                # ModuleRegistry + food module (later: pg)
    agent/                  # graph.py, state.py, nodes/, prompts/, trace.py
    tools/                  # one file per tool
    retrieval/              # chunking.py, embeddings.py, bm25.py, hybrid.py, aspects.py
    data/                   # db.py, models.py, importers/gform_csv.py, seed/
    memory/                 # profile.py
    api/                    # main.py, routes/
  ui/                       # streamlit_app.py, components/
  scripts/                  # seed_db.py, ingest.py, verify_data.py, query_cli.py
  eval/                     # queries.yaml, run_eval.py, report.md
  tests/
  docs/                     # this file, decisions log
  data/                     # runtime: food.db, qdrant/ (gitignored)
  logs/traces/
  README.md  CLAUDE.md  .env.example  requirements.txt  constraints-windows.txt  pyproject.toml
```

Changes vs your suggested structure: added `core/` (shared types so tools/agent don't import each other), `modules/` (the pluggability seam for the PG module), `scripts/` (CLIs out of the package), and `constraints-windows.txt` (pins for Smart App Control, as in DocMind).

---

## 11. Environment notes found during Phase 0

- `python` on PATH is **3.14**; the project will use a **3.11 venv** (`uv venv --python 3.11` or `py -3.11 -m venv .venv`), and every command uses module form (`python -m pip`, `python -m pytest`, …).
- Ollama has `gemma3:4b` and `llama3.2:3b` only. Phase 1+ needs:
  `ollama pull qwen2.5:7b` (~4.7 GB) and `ollama pull nomic-embed-text` (~270 MB).
- Tesseract is not installed → OCR module will use **easyocr** (pip-only, reuses CPU torch).
- Smart App Control: new native wheels (qdrant-client deps, numpy, etc.) are tested on import immediately and pinned in `constraints-windows.txt` if blocked.

---

## 12. Decisions needed from you

1. **Chat model default:** `qwen2.5:7b` (best JSON/tool reliability at 7B; recommended) vs `llama3.1:8b`. Both configurable via `.env`.
2. **Agent style:** structured plan-and-execute graph (recommended, §4) vs a free ReAct tool-calling loop.
3. **Campuses:** seed only CHRIST Central (recommended for now) or also Bannerghatta Road / Kengeri / Yeshwanthpur campuses?
4. **Git:** initialise a repo now (no commits unless you ask) — yes/no?
