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

## Parse-hang fix (run `20261204-222548`)

**Root cause: a regression from the dish fix.** Adding `dishes` to `NeedsSpec` also put it in the
JSON schema the model is constrained to fill. On q06, qwen2.5:7b filled it with an endless list
("no non-veg or non-vegetarian or non-satvik or ...") until the 300 s HTTP timeout. That is why the
tail appeared only in runs 2 and 3. Run 1's 322 s maximum was a different step (`synthesize` on q07).

Fixes:
- `dishes` is hidden from the model's schema (`SkipJsonSchema`). Only the rules fill it.
- Every LLM call has an output-token cap (parse 512, plan and synthesize 1024). A reply cut off at
  the cap fails at once, with no repair retry, and the existing fallbacks answer.

| Metric | Run 3 | Run 4 |
|---|---|---|
| Latency p50 / p95 / max | 13.6 s / 304 s / 319 s | 16.7 s / **37 s** / **39 s** |
| Hard-constraint violations | 0 / 121 | 0 / 121 |
| P@3 (baseline 0.712) / meal-time mismatches | 0.712 / 0 | 0.712 / 0 |
| Tool choice exact: raw plan → after repair | 70 % → 100 % | 56.7 % → 100 % |
| RAGAS faithfulness, qwen / gemma | 0.932 / 0.978 | 0.900 / 0.958 |
| RAGAS answer relevancy, qwen / gemma | 0.588 / 0.236 | 0.585 / 0.321 (11 noncommittal zeros) |

**Why two numbers moved the "wrong" way.** In runs 2 and 3, q06 and q22 never got an LLM parse:
they fell back to rules-only needs and a default plan, which happened to pick the right tools
quickly. Now the LLM really parses and plans them, adds tools nobody asked for (raw 56.7 %, the same
as run 1), and `repair_plan` removes them (100 % after repair). The median rose by about 3 s for the
same reason: real LLM work instead of an early fallback. RAGAS faithfulness moved by about 0.03,
which is within the judge-to-judge noise seen earlier (up to 0.67 apart on a single query).
