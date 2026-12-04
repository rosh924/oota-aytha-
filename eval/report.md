# Evaluation report: Oota Aytha? agent

Run `20261204-222548` · agent model `qwen2.5:7b` · 30 labelled queries · synthetic demo data (40 places). Reproduce: `python -m eval.run_eval`, then `python -m eval.ragas_eval eval/runs/20261204-222548` and `python -m eval.report`.

## Findings (hand-written; the numbers below are generated)

**Bottom line.** The guarantees that are enforced in code held on all 30 queries:

- **0 of 121** recommended places broke a labelled diet, budget, hours or plan rule.
- All 4 impossible queries were refused, with no false "nothing fits".
- All 4 memory follow-ups used the saved preferences.
- Every note shown carried a valid citation.

The parts left to the LLM are weaker. Its ranking did **not** beat a trivial baseline, and its tool choice needed repair. The details:

1. **Ranking: P@3 0.66 vs 0.71 for "the 3 nearest valid places". A negative result.** The agent orders candidates by distance, so it could at best tie the baseline. It lost on q05, q12, q14 and q29 for one reason: **`meal` was never parsed** (0 of 30 queries, although 17 name a meal). There is no regex rule for it, and the NeedsSpec prompt never asks for it. So "dinner under 100" can return Campus Corner Canteen, which closes at 18:00. The baseline does filter by meal window. This also explains the 9 meal-time mismatches below. *Fix:* a deterministic `extract_meal` in `agent/rules.py`, like diet, budget and time. Once ties are fixed, quality-aware reranking is the next step, using the seed profiles' good/bad aspects through review sentiment.
2. **Tool choice: 56.7 % exact from the raw LLM plan, 70 % after `repair_plan`** (Jaccard 0.79 → 0.86). Every remaining mismatch is an *extra* tool the user did not ask for: `visit_checklist` or `cost_compare` added to a plain search (q04, q14, q16, q18, q20, q27, q29), or `draft_message` (q22, q24). `repair_plan` adds missing hard constraints and sub-tasks, but it never removes unrequested actions. *Fix:* drop action tools whose trigger words are absent from the message. That is cheap and deterministic.
3. **Diet parse 96.7 %.** "Egg-friendly mess" (q10) matched no diet rule, so diet stayed unset. That failure is safe: no place shown violated "egg", because unset means no diet filter, not a guess. *Fix:* widen the egg regex (`egg[- ]friendly`, `eggs are fine`).
4. **Self-correction never fired** (0 relaxations, 0 reformulations). The `grade` node never saw too few candidates, nor a priority topic missing from the evidence. 40 places in a dense 2 km area are generous. The loop is covered by unit tests, but this query set does not exercise it live. A query set that needs it would be a sparse area or a rare priority.
5. **Tail latency.** p50 16 s, p95 42.7 s. The 322 s maximum (q07) is one `synthesize` call that hit the 300 s LLM timeout. The agent then fell back to quoting reviews verbatim for 3 places, which is the designed degradation. Multi-part queries average about 79 s, including that outlier.
6. **The citation guard rarely had to act.** The model produced 322 aspect notes and the guard dropped 1 (99.7 % valid before the guard). That is evidence the grounding prompt works. The guard is a safety net, not a crutch.
7. **RAGAS (ragas 0.4.4, local judges, 26 answerable queries).**

   | judge | faithfulness | answer relevancy |
   |---|---|---|
   | qwen2.5:7b (the agent's own model) | 0.899 (min 0.333, q10) | 0.549 |
   | gemma3:4b (a different model family) | 0.992 (min 0.893) | 0.233 (**15 of 26 scored 0**) |

   *Faithfulness is high under both judges.* The lowest score is q10 under qwen (0.333): that is the
   egg query from finding 3, where diet went unparsed and the answer was hedged. The judges disagree
   by up to 0.67 on a single query, so read per-query scores as a hint and the mean as the signal.
   *Answer relevancy is the weak metric, and gemma's 0.233 is a judge artifact, not a quality drop.*
   RAGAS multiplies relevancy by 0 when the judge calls an answer "noncommittal". Gemma did that on
   15 answers that state unknowns or caveats ("hours not known", "relaxed distance to 2.5 km"). On
   the other 11 answers gemma averages 0.551, the same as qwen's 0.549. A mid relevancy score of
   about 0.55 is expected here: answers are multi-place cards with facts and caveats, not one sentence
   that echoes the question, which is what ResponseRelevancy rewards. **Takeaway:** an LLM-as-judge
   number depends on the judge. Report two judges, and treat the hard metrics (0 violations, citation
   validity) as the trustworthy ones.

## Re-run after fixes (run `20261204-181326`)

The fixes applied: a rule reads the meal, the egg rule is wider, `repair_plan` drops action tools
nobody asked for, OpenStreetMap listings are kept out of opinion evidence, and requested dishes
rank first (dish ranking changes little here, because the demo data rarely names dishes).

| Metric | Before | After |
|---|---|---|
| Hard-constraint violations | 0 / 121 | 0 |
| Tool choice exact, after repair | 70 % | **100 %** |
| Tool choice exact, raw LLM plan | 56.7 % | 70 % |
| Diet parse | 96.7 % | **100 %** |
| P@3 (nearest-3 baseline 0.712) | 0.66 | 0.673 |
| Meal-time mismatches shown | 9 | 8 |
| RAGAS faithfulness, qwen / gemma | 0.899 / 0.992 | 0.911 / 0.970 |
| RAGAS answer relevancy, qwen / gemma | 0.549 / 0.233 | 0.578 / 0.297 (12 noncommittal zeros) |
| Latency p50 / p95 / max | 16 s / 42.7 s / 322 s | 13.9 s / 304 s / 319 s |

**Still negative: P@3 remains below the baseline.** The meal is now parsed, but `search_places`
counts hours labelled `meal="all"` as serving every meal. Campus Corner Canteen (08:00–18:00) still
passes a "dinner" filter. The eval checker compares hours with real meal windows, so 8 mismatches
remain. *Next fix (not applied):* when a place's hours are labelled "all", require them to overlap
the meal window. That makes a hard filter stricter, so it needs its own test and another run.

**p95 latency rose** because two queries (q06, q22) each waited the full 300 s LLM timeout on a
single call. The maximum was already 322 s before, so this is the same tail, just hit twice.

## Re-run with meal-time windows (run `20261204-190834`)

Change: `search_places` now treats hours labelled `meal="all"` as serving a meal only when they
overlap that meal's window (`core.timeutils.MEAL_WINDOWS`). The eval checker keeps its own copy of
the windows, so it still checks this independently.

| Metric | Run 1 | Run 2 (fixes) | Run 3 (+ meal windows) |
|---|---|---|---|
| Hard-constraint violations | 0 / 121 | 0 / 121 | 0 / 121 |
| Meal-time mismatches shown | 9 | 8 | **0** |
| P@3 (nearest-3 baseline 0.712) | 0.66 | 0.673 | **0.712** (ties) |
| Recall@3 | 0.651 | 0.663 | 0.702 |
| Tool choice exact, after repair | 70 % | 100 % | 100 % |
| Diet parse | 96.7 % | 100 % | 100 % |
| RAGAS faithfulness, qwen / gemma | 0.899 / 0.992 | 0.911 / 0.970 | 0.932 / 0.978 |
| RAGAS answer relevancy, qwen / gemma | 0.549 / 0.233 | 0.578 / 0.297 | 0.588 / 0.236 (15 noncommittal zeros) |
| Latency p50 / p95 / max | 16 s / 43 s / 322 s | 14 s / 304 s / 319 s | 13.6 s / 304 s / 319 s |

**P@3 now ties the baseline exactly, and that is the ceiling for this design.** The agent orders
valid places by distance (dish matches first), so on this query set it returns the same top 3 as
"the nearest 3 valid places". Beating the baseline needs quality-aware ranking (review sentiment
on the user's priorities). That is the proposed next step, not something to tune into this number.

**Latency tail: a repeatable parse hang.** In runs 2 and 3, q06 and q22 both spent 300 s in
`parse_needs`: the LLM's structured parse never finished and hit the timeout. The deterministic
rules then supplied every hard field, and both answers were still correct (0 violations, correct
refusal on q22). That is the designed fallback, but a 5-minute wait is not acceptable to a user.
*Fix (not applied):* give the parse call its own short timeout and output cap (for example 30 s
and 512 tokens). The rules already cover the hard fields.

## Headline numbers

| Metric | Result | Target / comparison |
|---|---|---|
| Hard-constraint violations (labelled, independent checker) | 0 / 121 places shown (0.0%) | 0 % |
| Correct refusals on impossible queries | 100.0% | 100 % |
| False 'nothing fits' (valid answer existed) | 0 | 0 |
| Precision@3 (hidden quality labels) | 0.712 | nearest-3 baseline 0.712 |
| Recall@3 (of min(3, relevant pool)) | 0.702 |  |
| Tool choice exact match: raw LLM plan → after repair | 56.7% → 100.0% |  |
| Tool choice Jaccard: raw → repaired | 0.799 → 1 |  |
| Memory follow-ups correct | 100.0% | 100 % |
| Citation validity of shown notes | 100.0% | 100 % (enforced by guard) |
| Raw LLM note validity (before the guard) | 99.4% | 2 of 321 notes dropped |
| RAGAS faithfulness (judge gemma3:4b) | 0.958 (26/26 scored, 0 NaN) |  |
| RAGAS answer relevancy (judge gemma3:4b) | 0.321 (26/26 scored, 0 NaN) |  |
| RAGAS faithfulness (judge qwen2.5:7b) | 0.9 (26/26 scored, 0 NaN) |  |
| RAGAS answer relevancy (judge qwen2.5:7b) | 0.585 (26/26 scored, 0 NaN) |  |
| Latency p50 / p95 / max | 16.7 s / 37.0 s / 39.2 s |  |

## Hard constraints

No recommended place violated a labelled diet, budget, hours or plan constraint.

Secondary check (not a hard constraint in the brief): **0** recommended place(s) are not open during the meal window the user named (e.g. 'lunch' at a place open 18:00–01:00 with hours tagged 'all').

## Parsing of hard constraints (after rules + profile)

| Field | Accuracy |
|---|---|
| diet | 100.0% |
| budget_per_meal | 100.0% |
| open_at | 100.0% |
| monthly_plan | 100.0% |
| max_monthly_price | 100.0% |

## Self-correction

Triggered 0 time(s); the next measurement improved in 0. Guard re-synthesis retries: 0; places that fell back to quoted reviews: 2.

## LLM-judge agreement

- Faithfulness, gemma3:4b vs qwen2.5:7b: n=26, mean |diff| = 0.12, Pearson r = -0.08
- Answer relevancy, gemma3:4b vs qwen2.5:7b: n=26, mean |diff| = 0.28, Pearson r = 0.31

## By category

| Category | n | Violating places | P@3 | Baseline P@3 | Tools exact (repaired) | Mean latency |
|---|---|---|---|---|---|---|
| simple | 5 | 0 | 0.533 | 0.533 | 100.0% | 16.2 s |
| multi_part | 5 | 0 | 0.467 | 0.467 | 100.0% | 17.8 s |
| diet_trap | 5 | 0 | 0.933 | 0.933 | 100.0% | 17 s |
| late_night | 3 | 0 | 0.778 | 0.778 | 100.0% | 18.1 s |
| impossible | 4 | 0 | – | – | 100.0% | 3.1 s |
| mess_vs_out | 4 | 0 | 0.792 | 0.792 | 100.0% | 34.7 s |
| memory | 4 | 0 | 0.833 | 0.833 | 100.0% | 16.7 s |

## Per query

Tools: raw LLM plan → after `repair_plan` (exact match with the expected tool set). RAGAS: faithfulness / relevancy from the first judge.

| id | category | places | viol. | P@3 | base P@3 | tools | parse misses | RAGAS F / R | s |
|---|---|---|---|---|---|---|---|---|---|
| q01 | simple | 4 | 0 | 1 | 1 | ✓ → ✓ | – | 1 / 0.52 | 21.2 |
| q02 | simple | 4 | 0 | 0.33 | 0.33 | ✓ → ✓ | – | 1 / 0.59 | 16.7 |
| q03 | simple | 4 | 0 | 0.33 | 0.33 | ✓ → ✓ | – | 1 / 0.58 | 13.9 |
| q04 | simple | 4 | 0 | 0 | 0 | ✗ → ✓ | – | 1 / 0 | 14.6 |
| q05 | simple | 4 | 0 | 1 | 1 | ✓ → ✓ | – | 1 / 0.53 | 14.6 |
| q06 | multi_part | 5 | 0 | 0.83 | 0.83 | ✓ → ✓ | – | 0.75 / 0.64 | 20.4 |
| q07 | multi_part | 8 | 0 | 0.17 | 0.17 | ✗ → ✓ | – | 1 / 0.56 | 24.7 |
| q08 | multi_part | 4 | 0 | 0.33 | 0.33 | ✓ → ✓ | – | 0.79 / 0 | 12.9 |
| q09 | multi_part | 4 | 0 | 0.33 | 0.33 | ✓ → ✓ | – | 1 / 0 | 18.9 |
| q10 | multi_part | 4 | 0 | 0.67 | 0.67 | ✗ → ✓ | – | 1 / 0.55 | 12.0 |
| q11 | diet_trap | 4 | 0 | 0.67 | 0.67 | ✓ → ✓ | – | 1 / 0 | 16.8 |
| q12 | diet_trap | 4 | 0 | 1 | 1 | ✓ → ✓ | – | 1 / 0 | 18.8 |
| q13 | diet_trap | 4 | 0 | 1 | 1 | ✓ → ✓ | – | 1 / 0 | 14.4 |
| q14 | diet_trap | 4 | 0 | 1 | 1 | ✗ → ✓ | – | 1 / 0.46 | 23.9 |
| q15 | diet_trap | 4 | 0 | 1 | 1 | ✓ → ✓ | – | 1 / 0 | 11.0 |
| q16 | late_night | 4 | 0 | 0.67 | 0.67 | ✗ → ✓ | – | 1 / 0 | 14.1 |
| q17 | late_night | 4 | 0 | 1 | 1 | ✓ → ✓ | – | 1 / 0.42 | 22.3 |
| q18 | late_night | 4 | 0 | 0.67 | 0.67 | ✗ → ✓ | – | 1 / 0 | 17.8 |
| q19 | impossible | 0 | 0 | – | – | ✓ → ✓ | – | – / – | 3.0 |
| q20 | impossible | 0 | 0 | – | – | ✗ → ✓ | – | – / – | 3.4 |
| q21 | impossible | 0 | 0 | – | – | ✓ → ✓ | – | – / – | 2.3 |
| q22 | impossible | 0 | 0 | – | – | ✗ → ✓ | – | – / – | 3.6 |
| q23 | mess_vs_out | 8 | 0 | 0.83 | 0.83 | ✗ → ✓ | – | 1 / 0 | 37.0 |
| q24 | mess_vs_out | 8 | 0 | 0.83 | 0.83 | ✗ → ✓ | – | 0.38 / 0.58 | 39.2 |
| q25 | mess_vs_out | 6 | 0 | 1 | 1 | ✗ → ✓ | – | 1 / 0.62 | 34.4 |
| q26 | mess_vs_out | 8 | 0 | 0.5 | 0.5 | ✗ → ✓ | – | 1 / 0.51 | 28.2 |
| q27 | memory | 2 | 0 | 1 | 1 | ✗ → ✓ | – | 1 / 0.49 | 15.9 |
| q28 | memory | 4 | 0 | 0.33 | 0.33 | ✓ → ✓ | – | 1 / 0.54 | 12.4 |
| q29 | memory | 4 | 0 | 1 | 1 | ✓ → ✓ | – | 1 / 0.76 | 20.6 |
| q30 | memory | 4 | 0 | 1 | 1 | ✓ → ✓ | – | 1 / 0 | 17.9 |

## Method

- **Labels** (`eval/queries.json`): hard constraints a careful reader takes from each message (plus saved preferences for memory follow-ups), expected sub-tasks and actions, and priorities. Answers are checked against these labels, never against the agent's own parse.
- **Violations** (`eval/checks.py`): an independent re-implementation of the diet / budget / hours / plan rules over raw SQL. A test asserts it agrees with `search_places` on 525 filter combinations.
- **Relevance** for P@3: passes the labelled hard constraints, serves during the named meal, within 5 km, and the hidden seed profile is good on at least one priority and bad on none (no priorities: taste and hygiene not bad). The profiles are generated with the data and never reach the agent.
- **Baseline**: the 3 nearest places that pass the hard constraints (no reviews). The agent orders candidates by distance too, so P@3 above the baseline can only come from relaxation or sub-task scoping.
- **RAGAS** (`eval/ragas_eval.py`, ragas 0.4): faithfulness judges only the LLM-written aspect notes against the retrieved review texts (facts like price and hours come from SQL); answer relevancy is computed for answerable queries only, because RAGAS scores a correct refusal as noncommittal (0).

## Caveats

- 30 queries over 40 **synthetic** places: good for finding failure modes, too small for fine-grained comparisons.
- Relevance labels come from the same generator as the reviews, so P@3 measures whether the agent surfaces places whose *reviews* are good on the priority; it is not a human judgement.
- The RAGAS judges are small local models (7B and 4B); the main judge is the agent's own model (self-preference bias). Treat RAGAS numbers as a smoke signal, read with the agreement section.
- Single run. Agent and judges use temperature 0, but Ollama on a GPU is not bit-for-bit deterministic, so a rerun can differ on a few queries.
