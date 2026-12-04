# Retrieval benchmark (synthetic corpus)

306 chunks, 13 paraphrased queries, embedder `ollama:nomic-embed-text`, k=10. Relevance = chunk contains a generator template snippet for the queried concept (objective labels, no LLM judge). Corpus-wide search (no place filter).

## Mean over queries

| variant | P@10 | R@10 | MRR | nDCG@10 |
|---|---|---|---|---|
| bm25 (no synonyms) | 0.585 | 0.326 | 0.819 | 0.664 |
| bm25 (+synonyms) | 0.646 | 0.365 | 0.857 | 0.731 |
| bm25 (+synonyms, +header) | 0.615 | 0.361 | 0.865 | 0.702 |
| dense (raw text) | 0.738 | 0.390 | 0.910 | 0.785 |
| dense (+header) | 0.631 | 0.374 | 0.910 | 0.691 |
| hybrid RRF (+header) | 0.677 | 0.385 | 0.936 | 0.771 |
| hybrid RRF (raw text) [default] | 0.754 | 0.420 | 0.933 | 0.825 |

## nDCG@10 per query

| query | #rel | bm25 (no synonyms) | bm25 (+synonyms) | bm25 (+synonyms, +header) | dense (raw text) | dense (+header) | hybrid RRF (+header) | hybrid RRF (raw text) [default] |
|---|---|---|---|---|---|---|---|---|
| did anyone get sick or find insects in the food | 18 | 0.29 | 0.87 | 0.87 | **0.93** | 0.61 | 0.79 | 0.86 |
| spotless kitchen with purified drinking water | 36 | **1.00** | **1.00** | **1.00** | **1.00** | 0.87 | **1.00** | **1.00** |
| food that tastes like home cooking | 47 | 0.93 | 0.93 | 0.53 | **1.00** | 0.73 | 0.68 | **1.00** |
| food was stale or greasy | 14 | 0.47 | 0.47 | 0.47 | 0.62 | **0.69** | 0.52 | 0.59 |
| staff misbehaved or made us wait forever | 12 | 0.00 | 0.00 | 0.00 | **0.57** | 0.39 | 0.08 | 0.07 |
| they increased the prices recently | 21 | 0.21 | 0.21 | 0.24 | **1.00** | **1.00** | 0.78 | 0.85 |
| Jain meals without onion and garlic | 17 | 0.93 | 0.94 | 0.93 | **1.00** | **1.00** | **1.00** | **1.00** |
| somewhere to eat after the library closes at night | 13 | 0.72 | 0.94 | **1.00** | 0.86 | 0.70 | 0.86 | **1.00** |
| lunch box brought to my PG | 14 | **0.65** | **0.65** | **0.65** | 0.56 | 0.44 | 0.51 | 0.64 |
| is a monthly mess subscription worth the money | 18 | 0.79 | 0.85 | 0.80 | 0.64 | 0.58 | **0.94** | 0.78 |
| big servings and I can get extra rice | 35 | 0.66 | 0.66 | 0.63 | **0.93** | 0.87 | **0.93** | **0.93** |
| the plate was too small to fill me up | 4 | **1.00** | **1.00** | **1.00** | 0.33 | 0.61 | **1.00** | **1.00** |
| cheap food that fits a student budget | 35 | **1.00** | **1.00** | **1.00** | 0.75 | 0.50 | 0.94 | **1.00** |
