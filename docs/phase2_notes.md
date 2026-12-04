# Phase 2: Retrieval

## What was built
| Piece | File |
|-------|------|
| Hard-constraint place search (diet, diet-aware budget, hours incl. midnight, meal, plan, distance) with per-constraint exclusion counts and near misses | `app/retrieval/place_search.py`, `app/core/schemas.py` |
| BM25 index with tokenizer, plural folding, and student-vocabulary synonym expansion | `app/retrieval/bm25.py` |
| Hybrid retriever: BM25 + dense (Qdrant, payload filters) fused with RRF; aspect boost; per-place cap; `search_by_place` | `app/retrieval/hybrid.py` |
| Query CLI (`--compare`, `--by-place`, all filters) | `scripts/query_cli.py` |
| Retrieval benchmark with ablations → `eval/retrieval_bench.md` | `eval/retrieval_bench.py` |
| Tests: 69 in total (18 new) | `tests/test_place_search.py`, `tests/test_hybrid.py` |

## Benchmark (13 paraphrased queries, objective labels from the generator templates)
| variant | P@10 | MRR | nDCG@10 |
|---|---|---|---|
| BM25 (no synonyms) | 0.585 | 0.819 | 0.664 |
| BM25 + synonyms | 0.646 | 0.857 | 0.731 |
| dense (raw text) | 0.738 | 0.910 | 0.785 |
| dense + contextual header | 0.631 | 0.910 | 0.691 |
| **hybrid RRF (raw text), default** | **0.754** | **0.933** | **0.825** |

The full per-query table is in `eval/retrieval_bench.md`.

## Decisions to defend
1. **Gate first, then retrieve.** `search_places` applies hard constraints in code. Retrieval only
   sees the IDs that passed. A test proves BM25 *would* surface the Jain "trap" place from its
   review text, which is exactly why the gate exists.
2. **The diet model is "what the user can eat"** (`any / egg / veg / pure_veg / jain`). I added
   `pure_veg`: some vegetarians won't eat in a kitchen that cooks meat, which is different from
   "veg food available". (This changes the `NeedsSpec` in the Phase 0 doc slightly.)
3. **Budget is diet-aware.** The effective price is the cheapest menu item the user can eat. A
   place with ₹50 veg rolls but a ₹150 Jain thali fails "Jain under ₹100".
4. **Unknown is not a pass.** Unknown price or coordinates fail a hard check unless the caller
   opts in (`include_unknown_price`). Crowd-sourced data is incomplete, and guessing would break
   the 0 % violation target.
5. **Near misses and exclusion counts** give the agent its self-correction signal without an
   LLM: "2 Jain places fail only on distance (soft), so they can be relaxed with a note".
   Constraints that fail on diet, budget or hours are never relaxed.
6. **RRF instead of score blending.** Cosine scores are bunched into a narrow band (about 0.65–0.74),
   while BM25 scores are unbounded. Ranks need no calibration. Hybrid beats its best component
   (dense) by +0.04 nDCG and BM25 by +0.09.
7. **Measured, then changed my mind: no contextual header.** I added it in Phase 1 by intuition.
   The benchmark showed it *hurts* both BM25 (−0.03) and dense (−0.09). The header dilutes
   short reviews, and place-name matching is unnecessary because retrieval is place-scoped. It
   is now off by default (`FF_EMBED_HEADER`) and kept as a documented ablation. This makes a good
   interview story: measure before you keep a "best practice".
8. **Aspect boost as an extra RRF list.** It is a dense list restricted to chunks tagged with
   the aspect, so negative hygiene reviews surface for "hygiene matters". It adds no new
   machinery, just one more ranked list.
9. **`search_by_place`** guarantees evidence per candidate. An empty list for a place is the
   explicit "thin retrieval" signal Phase 3 uses to reformulate.
10. **The index records its embedder.** Querying with a different embedder raises
    `EmbedderMismatchError` instead of silently returning garbage.

## Known weaknesses (honest)
- **Negated or sentiment-heavy queries.** "Staff misbehaved or made us wait forever" gets
  nDCG 0.07 with hybrid vs 0.57 with dense alone. BM25 matches "staff" in *positive* reviews
  ("staff are polite") and RRF lets that noise in. Options for Phase 5: weighted RRF, a
  cross-encoder reranker (bge-reranker), or sentiment-aware boosting. They'll be measured, not
  assumed.
- **Sentiment is review-level and rating-dominated.** A 4-star review saying "Jain paneer roti
  was disappointing" is tagged `pos`. The Phase 3 synthesizer works aspect by aspect from the
  text itself, so it does not rely on this tag.
- **The benchmark runs on synthetic, template-built data.** Absolute numbers are optimistic. The
  *relative* ordering of variants is what's useful. It should be re-run once real Google Form
  data arrives.
- **Naive plural folding** ("rs" stays, "dosas" → "dosa"). It's fine for this corpus, and a
  real stemmer is a cheap later swap.
