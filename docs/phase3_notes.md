# Phase 3: Agent (LangGraph)

## What was built
| Piece | File |
|-------|------|
| Thin Ollama client: JSON-schema structured output, Pydantic validation, one repair retry, `LLMError`; `ScriptedLLM` for offline tests | `app/agent/llm.py` |
| State models (NeedsSpec, Plan, SubTask, PlaceNotes, PlaceVerdict, GuardReport, AgentAnswer…) | `app/agent/state.py` |
| Regex rules for hard fields (diet, budget, time, monthly plan, priorities) | `app/agent/rules.py` |
| Nodes: parse_needs → load_profile → plan → [start_subtask → search_places → retrieve → grade → relax / reformulate → synthesize → guard]* → actions → update_profile → respond | `app/agent/nodes/*.py`, `app/agent/graph.py` |
| Tools: cost_compare, commute (heuristic, optional ORS), draft_message, visit_checklist, schedule_visit (.ics stub) | `app/tools/` |
| Persistent preference memory (diet, priorities, campus) | `app/memory/profile.py` |
| Markdown renderer (facts rendered by code, comparison line built from checked notes) | `app/agent/render.py` |
| JSONL trace per question + CLI (`--user`, `--reset-profile`, `--mermaid`, `--no-trace`) | `app/agent/trace.py`, `scripts/chat_cli.py` |
| Graph diagram | `docs/agent_graph.md` |
| Tests: 115 in total (112 offline + 3 `ollama`-marked live-model tests) | `tests/test_agent.py`, `tests/test_tools_rules.py`, `tests/test_agent_live.py` |

## Decisions to defend
1. **Plan-and-execute, not a free ReAct loop.** The planner emits at most 3 typed sub-tasks
   (`find_food`, `find_mess_plan`) and a list of actions. Each sub-task runs through a fixed
   search → retrieve → grade sub-graph. A 7B model choosing tools turn by turn was the main
   failure risk; a typed plan is checkable, and `repair_plan` fixes it deterministically.
2. **The LLM never sets a hard constraint alone** (three layers):
   - regex rules override the LLM on diet, budget, time and monthly price;
   - plausibility checks (a monthly plan under ₹1,000 or a meal over ₹1,000 is not credible);
   - a **grounding check**: a value only the LLM produced is kept only if the message contains
     evidence for it (a diet word, the same number, a time expression).

   `repair_plan` re-applies any hard constraint a plan tries to drop.
3. **Self-correction signals are deterministic.** `grade` decides with no LLM:
   - **Relax:** fewer than 2 candidates and a soft near miss → widen distance (3 km, then 5 km),
     and say so in the answer.
   - **Reformulate:** "thin evidence" means coverage, i.e. the share of priority topics (plus
     "jain" for Jain users) that appear in at least one retrieved chunk. Under 50% → rewrite the
     query with topic vocabulary.

   Both loops are bounded at 2.
4. **Per-place synthesis.** One small LLM call per place, given only that place's evidence, so
   cross-place citations are impossible by construction. Total latency was about the same as one
   big call. The LLM writes only `PlaceNotes` (1–5 aspect notes, each with citations).
   Verdict, caveat, prices, hours and the "In short" line are built in code.
5. **The guard runs after every synthesis:**
   - re-runs the hard-constraint search;
   - drops citations that aren't in that place's evidence;
   - lets menu text support only "value" claims;
   - strips citation-like text from prose;
   - re-synthesises bad places once, then falls back to extractive quotes (the sentence that
     is mainly about the aspect, with negation-aware sentiment).
6. **Honest failure.** When nothing passes, the agent says so. It lists near misses that fail
   exactly one requirement, or, when none exist, per-requirement exclusion counts so the user
   can see the biggest blocker. It never "suggests something close" that breaks a hard constraint.
7. **Memory.** A diet is saved only when stated as identity ("I'm Jain"). "Chicken biryani
   tonight" is a one-off and doesn't overwrite it, and an explicit diet in a message beats the
   profile.
8. **A thin Ollama client instead of LangChain chat/tool wrappers.** Ollama's `format=<JSON
   schema>` with Pydantic validation was more reliable than tool-calling on qwen2.5:7b, and it
   keeps the dependency surface small. LangGraph is used only for the graph and state.
9. **Actions are deterministic tools.** The WhatsApp draft is a template (no invented facts).
   It never sends, and gives no wa.me link for synthetic or fake numbers. The draft's intent
   follows the user's request (trial meal / plan details / hours), else the place type.

## Bugs found in live runs (each now has a regression test)
| # | Symptom on qwen2.5:7b | Fix |
|---|---|---|
| 1 | `max_monthly_price=100`: per-meal budget copied into the monthly field | plausibility checks |
| 2 | One place's reviews cited for another place | per-place synthesis |
| 3 | Uncited free-text "In short" summary | comparison line built in code from checked notes |
| 4 | Fallback quoted the wrong sentence ("not clean" shown as positive hygiene) | sentence-level aspect choice + negation in `tag_sentiment` |
| 5 | `schedule_visit` added though the user never asked | regex on the user's message in `repair_plan` |
| 6 | LLM returned empty `aspects` | `PlaceNotes.aspects` requires 1–5 items |
| 7 | Menu text cited as evidence for hygiene | guard: menu ids only for "value" |
| 8 | **Critical:** for "a mess under 4000 a month", the LLM invented `diet=veg`, which blocked a saved Jain profile and returned non-Jain messes | grounding check on LLM-only hard fields |
| 9 | "Draft a message asking about a trial meal" produced an opening-hours question | `message_intent` reads the user's request |
| 10 | An impossible query gave no hint about what to change when no place missed by only one requirement | render per-requirement exclusion counts |

Bug 8 is the best interview story. Every unit test passed while it existed, because the tests
fed the LLM's parse straight in. It was found only by reading a live run's places against the
user's profile. Lesson: test the property ("a Jain user never sees a non-Jain place"), not just
the parser.

## Live results (qwen2.5:7b, CPU/GPU on this laptop)
| Query | Outcome | Time |
|---|---|---|
| Example (Jain, ≤₹100, after 9:30 PM, hygiene, mess plan, draft + checklist) | 2 sub-tasks, 4 food + 1 mess, cost comparison, draft, checklist, 0 guard rejections | ~22 s |
| Follow-up "mess under 4000 a month" (`--user demo`) | saved Jain profile applied; only Jain messes | ~15 s |
| Cheap veg lunch, big portions, trial-meal draft (new user) | 4 places, portion notes cited, correct trial-meal draft | ~17 s |
| Jain under ₹30 at 2 am | refuses; shows the hours blocker (40/40 fail) | ~5 s |

Most of the time is LLM calls: parse ~4.5 s, plan ~2 s, about 1.5–4.5 s per place synthesised.
Retrieval is ~2 s and SQL is negligible.

## Known weaknesses (to measure in Phase 5, not hidden)
- **Aspect labels are sometimes wrong.** "Generous portions" was labelled Service, and "too
  oily" Hygiene. A wrong label on a priority aspect can trigger a misleading caveat. A possible
  fix is to cross-check the label with the deterministic `aspect_scores` lexicon and relabel
  when they disagree strongly.
- **Sentiment is sometimes off.** "Taste is okay, nothing special" was marked 👎 (mixed would
  be fairer). Again, the lexicon could veto.
- **cost_compare baseline is optimistic.** It uses the median cheapest compatible item, which
  underestimates a full meal. For a mess-only question there is no food sub-task, so the
  comparison is skipped.
- **The raw plan usually needs repairs** (e.g. 3 repairs on the follow-up), so the planner adds
  little beyond the rules. Phase 5 will report tool-choice accuracy for raw vs repaired plans.
- Latency of 15–22 s is acceptable for a demo, not for chat. Options: a smaller parse model,
  parallel per-place synthesis, or caching.
