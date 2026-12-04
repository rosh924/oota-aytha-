# Phase 1 — Data layer: what was built and why

## Built
| Piece | File(s) |
|-------|---------|
| Settings (`FF_*` env / `.env`) | `app/config.py` |
| Shared enums, Pydantic models, geo, time, aspect tagger | `app/core/` |
| SQLite schema + connection | `app/data/schema.sql`, `app/data/db.py` |
| Insert/merge logic, menu→text docs | `app/data/repository.py` |
| Synthetic seed (40 places, 306 docs) | `app/data/seed/{templates,generate,load}.py`, `synthetic_places.json` |
| Google Form CSV importer | `app/data/importers/gform_csv.py` |
| Chunking, embedders, Qdrant wrapper, indexer | `app/retrieval/` |
| CLIs | `scripts/{seed_db,import_csv,ingest,verify_data}.py` |
| Tests (51) | `tests/` |

## Decisions to defend in interviews
1. **SQLite is the single source of truth; Qdrant is derived.** The index is rebuilt in full
   (306 chunks, about 25 s with nomic on CPU/GPU), so it can never drift from the DB. Point IDs are
   `uuid5(cite_id)`, so incremental upserts are possible later without duplicates.
2. **Validate at the boundary with Pydantic.** `PlaceIn` rejects contradictions such as
   `veg_only + egg`, half coordinates and inverted price ranges. It caught a real bug in my own
   seed during development.
3. **Jain ≠ veg.** Diet is a set of place-level tags (`veg_only`, `jain_available`, `satvik`,
   `egg`, `non_veg`), and a Jain request must match `jain_available`. A review *claiming* Jain
   options does not create the tag (see the "Midnight Rolls Corner" trap).
4. **Midnight-crossing hours.** `closes < opens` means the window wraps past midnight. One small
   function, `is_open_at`, is tested at the boundaries (close time is exclusive).
5. **Merge policy for crowd-sourced data.** The same `name|area` merges. Existing facts win
   (conflicts are reported, not silently overwritten), new reviews are appended, and exact
   duplicates are skipped.
6. **Robust CSV import.** Google Forms headers are question text, so they are matched through
   an alias table, with an optional JSON override. Bad rows are reported, not fatal. Column-count
   mismatches are detected. `--dry-run` validates without writing.
7. **1 review = 1 chunk, with a contextual header.** Citations stay exact. The header (place,
   type, area, doc type) is added only to the embedded text, so "very clean, RO water" is
   still findable by place name.
8. **Deterministic aspect/sentiment tagging** with a keyword lexicon and word boundaries
   ("breakfast" doesn't trigger *service*). It's cheap, testable and stored as Qdrant payload,
   so hygiene-specific (including negative) evidence can be pulled on purpose.
9. **Pluggable embedders.** Ollama `nomic-embed-text` uses its required `search_document:` /
   `search_query:` prefixes. sentence-transformers is the fallback. A hashed bag-of-words
   `FakeEmbedder` makes tests run without a model server. The index records which embedder
   built it.
10. **Reproducible synthetic data.** Templates plus a fixed RNG, no LLM. Twelve scenario places
    exist specifically for evaluation. Hidden `_profile` / `_scenario` keys are ground truth and
    never reach the DB.

## Observations carried into Phase 2
- nomic cosine scores are compressed (about 0.67–0.71 for the top 5). Dense scores alone can't
  separate a good hit from an average one. This is why Phase 2 fuses BM25 and dense results
  by **rank** (RRF), not by score.
- In the hygiene demo query, a chunk can rank high because of its header rather than its body.
  Phase 2 will compare embedding with and without the header.
- The CSV importer warns "needs geocoding" for a submission without coordinates, even when that
  place already has coordinates from an earlier row. This is cosmetic: the merge keeps the
  existing coordinates.

## Environment findings
- `uv venv` (current uv) writes a venv launcher that Smart App Control blocks. The stdlib
  `venv` from the uv-managed Python works: `py -V:Astral/CPython3.11.16 -m venv .venv`.
- `grpcio` 1.86 (pulled in by qdrant-client) is blocked, so it's pinned to `1.74.0` in
  `constraints-windows.txt`.
