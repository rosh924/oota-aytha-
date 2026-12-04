# Phase 6: README and reproducible setup

## What was built
| Piece | File |
|-------|------|
| README: what it is, architecture diagram, one question step by step, data sources, Windows setup, usage (web, CLI, API), evaluation results with the negative ones, layout, design decisions, limitations, troubleshooting, attribution | `README.md` |
| `verify_data` checks the live OSM DB by default and the demo scenario with `--demo` (it crashed on real data) | `scripts/verify_data.py` |
| Retrieval benchmark reads the labelled demo corpus (it failed on the live OSM DB) | `eval/retrieval_bench.py` |
| `query_cli` no longer crashes on places with no price; shows "N pass (showing 20)" | `scripts/query_cli.py` |
| OSM snapshot kept out of `.gitignore` (`data/*` + `!data/osm/`), so a fresh clone can set up offline | `.gitignore` |
| CLAUDE.md commands match the README setup order | `CLAUDE.md` |

## How the README was verified
Every setup and usage command was run against a **fresh, empty data folder** (`FF_DB_PATH`,
`FF_QDRANT_PATH` and `FF_DEMO_DIR` pointed at a temp dir), in README order:
`seed_db` → `import_osm --from-file … --replace` (359 places) → `ingest` (179 chunks) →
`seed_db --demo` → `ingest --demo` (306 chunks) → `verify_data` and `verify_data --demo` (all pass) →
`chat_cli "Biryani near S.G. Palya"` → `query_cli` → `import_csv --dry-run` → `uvicorn`
(`/api/health`, `/` and `/docs` return 200). `retrieval_bench` reproduced its earlier numbers exactly.
Running the commands surfaced three scripts that broke on real data (above); all are fixed. 161 tests passed at the end of Phase 6 (164 after the parse-hang fix).

Not verified here: `pip install` into a brand-new venv (the existing venv was used), and the
optional OCR install.

## Decisions to defend
1. **Module-form commands everywhere** (`.\.venv\Scripts\python.exe -m …`): Smart App Control blocks
   venv executables such as `pip.exe` and `uvicorn.exe`, so the README never relies on them.
2. **Setup from a saved OpenStreetMap snapshot by default:** the public Overpass servers are often
   busy, and a snapshot makes setup reproducible. Refetching is one flag away.
3. **The README leads with the honest numbers**, including the first-run loss to the baseline and
   the judge-dependent RAGAS scores, because the eval story is the project's strongest point.
4. **Live and demo data are separated in every tool**, not only the eval: the scripts that need
   ground truth (`retrieval_bench`, `verify_data --demo`) read `data/demo`.

## Interview notes
- "I verified the README by running it from scratch against an empty data folder. That caught three
  scripts that only worked on synthetic data."
- "The README tells you when the agent lost to a baseline, why, and what fixed it. A reviewer trusts
  the other numbers more because of that."
