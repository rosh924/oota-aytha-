# Phase 4: API + web app (+ optional OCR)

## What was built
| Piece | File |
|-------|------|
| FastAPI app: web UI at `/`, JSON API under `/api`, OpenAPI docs at `/docs` | `app/api/main.py` |
| Service layer: one agent behind one lock; health check; menu contributions with incremental indexing | `app/api/service.py` |
| Request/response models (validated user id, message length, menu items that *require* a diet) | `app/api/schemas.py` |
| Streaming answers: `/api/ask/stream` sends each trace event as NDJSON while the agent works | `app/api/main.py`, `Tracer(listener=...)` |
| Optional menu OCR (easyocr): row grouping, price-line parsing, diet *hints* only | `app/data/importers/menu_ocr.py`, `requirements-ocr.txt` |
| Repository helpers: `add_document`, `add_menu_items`, `place_detail`; retriever `add_chunks` | `app/data/repository.py`, `app/retrieval/hybrid.py` |
| Web app: Ask (chat + live steps + map + cited place cards + actions), Browse (hard filters + map + details), Add a menu (OCR or typed) | `web/index.html`, `web/styles.css`, `web/app.js` |
| Tests: 129 in total (14 new API/OCR/web tests) | `tests/test_api.py` |

### Endpoints
| Method | Path | Notes |
|---|---|---|
| GET | `/api/health` | Ollama reachable, model pulled, counts, index metadata, OCR installed |
| GET | `/api/campuses` | for the map |
| POST | `/api/ask` | full `AgentAnswer` + trace |
| POST | `/api/ask/stream` | NDJSON: `status` / `event` … then `answer` or `error` |
| POST | `/api/places/search` | the same hard-constraint gate the agent uses (no LLM) |
| GET | `/api/places/{id}` | hours, menu, plans, all documents with cite ids |
| POST | `/api/places/{id}/menu` | save a reviewed menu → SQLite → indexed immediately |
| POST | `/api/ocr/menu` | preview only; 503 with install hint if easyocr is absent |
| GET/DELETE | `/api/profile/{user}` | view or forget saved preferences |

## Decisions to defend
1. **A custom web app instead of Streamlit** (your choice in this phase; the Phase 0 design
   said Streamlit + folium). Plain HTML/CSS/JS served by FastAPI:
   - one process and one command;
   - no Node toolchain, so nothing new for Smart App Control to block;
   - a UI built from structured JSON (cards, citation popovers, action widgets) rather than
     rendered markdown.

   Trade-off: more code to own than Streamlit. Leaflet comes from a CDN with SRI hashes, so
   the map needs internet (as do the map tiles). Everything else works offline, and the page
   says so if the map can't load.
2. **The UI is a renderer, not a decider.** Every fact (price, hours, distance, verdicts,
   the "In short" line) arrives from the API, computed in Python. The frontend never
   filters or ranks. The comparison line became a structured field (`SubtaskResult.comparison`)
   so the UI doesn't have to parse markdown.
3. **XSS-safe by construction.** Reviews and menus are user-contributed text. All DOM is
   built with a tiny `h()` helper that inserts text via `textContent`. There is no `innerHTML`
   with data anywhere (the only HTML string is the marker icon, which contains a number).
4. **One lock, honestly.** SQLite connection + embedded Qdrant + a single local model can't
   serve parallel requests anyway. Serialising them is the real throughput, and the stream
   tells a second user "waiting for another question to finish". Scaling out would need a
   Qdrant server, a connection per request and a job queue in front of the model.
5. **Streaming progress instead of a spinner.** Answers take 15–25 s (≈40 s on a cold model).
   NDJSON over a plain POST (not SSE or WebSockets) was the simplest thing that works with
   `fetch()`: the agent runs in a worker thread, a `Tracer` listener pushes events onto a
   queue, and a generator yields them. A broken listener can never break the agent.
6. **OCR can suggest, never decide.**
   - OCR text is stored as a `menu_text` document: citable as `M…` and usable only for
     *value* claims (Phase 3 guard).
   - Structured menu items feed the hard budget filter, so each needs a diet **the user
     chooses**. The API schema has no default, and the UI blocks saving until every row has one.
   - Diet "hints" from keywords are shown but never pre-selected.
   - Prices are read only from a trailing 1–4 digit number not preceded by a digit, so a
     phone number is never read as ₹3210 (unit test).
7. **Contributions are searchable at once.** The flow is SQLite first (the source of truth),
   then the new chunks are embedded and upserted into Qdrant, and BM25 is rebuilt (its
   statistics are corpus-wide; ~300 docs takes milliseconds). No full re-ingest is needed.
8. **Static files are always revalidated** (`Cache-Control: no-cache`, ETag → 304). Found while
   verifying: the browser kept running a stale `app.js` against the new API.

## Bugs found while verifying in the browser (all fixed)
| Symptom | Cause | Fix |
|---|---|---|
| Side map squashed to a sliver after an answer | the growing steps list shrank the flex column | map card `flex: none`, steps list scrolls |
| "[object HTMLHeadingElement]" in the place dialog; "null" text risk | `replaceChildren()` neither flattens arrays nor skips null | `fill()` helper used everywhere |
| Filtered search showed 38 of 40 instead of 4 | the default search (on tab open) finished after the filtered one | sequence number: only the newest response renders |
| Browse map half grey and wrongly zoomed | map created and fitted while its tab was hidden (0 px wide) | `ResizeObserver`: resize + deferred fit when visible |
| Old UI code kept running after edits | heuristic browser caching | no-cache middleware |
| Server console showed no agent steps | no logging config under uvicorn | `basicConfig` when the real server starts |

## Verified live (qwen2.5:7b, in the browser)
- Example query: steps streamed live, 2 sections, 5 cards / 5 markers, 28 citation chips with
  working popovers, cost comparison + WhatsApp draft (no link: synthetic number) + checklist.
  41.5 s total on a cold model (first parse 19.9 s); 22 s warm.
- Follow-up "mess under 4000 a month" as `demo`: saved Jain + hygiene preferences applied, only
  Jain messes, 14.8 s.
- Browse: Jain / ≤ ₹100 / open 21:30 gives 4 of 40 pass, with failing counts (diet 32, hours 9,
  budget 3, distance 2) and near misses.
- Add a menu: place preselected from the details dialog; OCR correctly disabled with the
  install hint (easyocr not installed); saving blocked until a diet is chosen. A real save
  was tested only in the test suite, to keep the demo database clean.
- Phone width (375 px): the conversation comes first, the steps panel is hidden (the thinking
  bubble shows the current step).

## Not done / known gaps
- **easyocr is not installed or tested on this machine.** It needs CPU torch (large). The
  parsing and row grouping are unit-tested with synthetic OCR boxes; the real model is not.
  Install with `python -m pip install -r requirements-ocr.txt -c constraints-windows.txt`.
- **`app/modules/` (the pluggable module registry, design invariant 6) was never built.** Food
  logic lives directly in the agent, retrieval and API. This is needed before a PG/hostel module.
  Propose it as its own step before Phase 6.
- No authentication: the "profile name" is a label, not an account. Fine for a local demo;
  bind to `127.0.0.1` only.
- The running server holds the embedded Qdrant lock, so stop it before `python -m scripts.ingest`.
- The model still mislabels some aspects/sentiments (Phase 3 known weakness). The UI shows
  them faithfully, e.g. "Generous portions" marked as a concern.
