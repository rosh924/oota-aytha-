"""Sanity-check the data layer end to end and print a short report.

    python -m scripts.verify_data           # live data (OpenStreetMap places)
    python -m scripts.verify_data --demo    # synthetic demo dataset in data/demo (used by the eval)

Checks DB integrity and that Qdrant holds every chunk. On the demo dataset it also checks the
scenario places the evaluation depends on and a metadata-filtered query. Exits 1 if any check fails.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import time

from app.config import get_settings
from app.core.schemas import PlaceFilters
from app.data.db import connect
from app.retrieval.embeddings import get_embedder
from app.retrieval.indexer import load_chunks, read_meta
from app.retrieval.place_search import search_places
from app.retrieval.vector_store import QdrantStore

FAILS: list[str] = []


def check(ok: bool, msg: str) -> None:
    print(("  PASS " if ok else "  FAIL ") + msg)
    if not ok:
        FAILS.append(msg)


def jain_dinner_candidates(conn, budget: float, at: time) -> list[str]:
    """The brief's example query through the real hard-constraint gate (no distance limit)."""
    f = PlaceFilters(diet="jain", budget_per_meal=budget, open_at=at, max_distance_km=None)
    return [p.name for p in search_places(conn, f).places]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--demo", action="store_true", help="check the synthetic demo dataset (data/demo)")
    a = ap.parse_args()
    s = get_settings().demo() if a.demo else get_settings()
    conn = connect(s.db_file)
    q = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731

    print("== SQLite ==", s.db_file)
    for t in ("places", "opening_hours", "menu_items", "meal_plans", "documents"):
        print(f"  {t:14s} {q(f'SELECT COUNT(*) FROM {t}')}")
    print("  by type:", dict(Counter(r[0] for r in conn.execute("SELECT type FROM places"))))
    print("  docs by type:", dict(Counter(r[0] for r in conn.execute("SELECT doc_type FROM documents"))))
    aspects = Counter(a for r in conn.execute("SELECT aspects FROM documents") for a in json.loads(r[0]))
    print("  aspect tags:", dict(aspects))

    print("== Integrity ==")
    check(q("SELECT COUNT(*) FROM documents WHERE cite_id IS NULL") == 0, "every document has a cite_id")
    check(conn.execute("PRAGMA foreign_key_check").fetchone() is None, "no foreign-key violations")
    check(q("SELECT COUNT(*) FROM campuses") >= 1, "campus table loaded")
    if not q("SELECT COUNT(*) FROM places WHERE source='seed'"):
        live_checks(conn, s, q)
        return finish(conn)
    check(q("SELECT COUNT(*) FROM places") >= 40, ">= 40 places")
    check(q("SELECT COUNT(*) FROM places p WHERE NOT EXISTS (SELECT 1 FROM opening_hours h "
            "WHERE h.place_id=p.id)") == 0, "every place has opening hours")
    check(q("SELECT COUNT(*) FROM places WHERE source='seed' AND synthetic=0") == 0,
          "all seed places are marked synthetic")
    check(q("SELECT MAX(distance_km) FROM places WHERE source='seed'") < 3.5,
          f"seed places within 3.5 km of campus (max {q('SELECT MAX(distance_km) FROM places'):.2f} km)")

    print("== Scenario: Jain dinner <= Rs 100 open at 21:30 ==")
    names = jain_dinner_candidates(conn, 100, time(21, 30))
    print("  candidates:", names)
    check("Shree Mahaveer Jain Bhojanalaya" in names, "valid Jain mess is a candidate")
    check("Late Bite Dosa Camp" in names, "late-night Jain place is a candidate")
    for bad, why in (("Gujarati Thali House", "over budget"), ("Satvik Rasoi Tiffins", "closes 21:15"),
                     ("Midnight Rolls Corner", "review claims Jain but no jain tag")):
        check(bad not in names, f"{bad} excluded ({why})")

    print("== Qdrant ==", s.qdrant_dir)
    meta = read_meta(s.qdrant_dir)
    if meta is None:
        check(False, "index built (run: python -m scripts.ingest)")
        sys.exit(1)
    print("  built with:", meta)
    backend = "fake" if meta["embedder"] == "fake" else s.embed_backend
    embedder = get_embedder(s.model_copy(update={"embed_backend": backend}))
    store = QdrantStore(s.qdrant_dir, s.qdrant_collection)
    check(store.count() == len(load_chunks(conn)), f"Qdrant has all {store.count()} chunks")

    ids = [r[0] for r in conn.execute(
        f"SELECT id FROM places WHERE name IN ({','.join('?' * len(names))})", names)]
    query = "is the kitchen clean and hygienic, any stomach problems?"
    hits = store.search(embedder.embed_query(query), k=5,
                        flt=store.build_filter(place_ids=ids, aspects=["hygiene"]))
    print(f"  query: {query!r} (filtered to {len(ids)} candidate places, aspect=hygiene)")
    for h in hits:
        print(f"   [{h.chunk_id}] {h.score:.3f} {h.payload['place_name']}: {h.payload['text'][:90]}")
    check(bool(hits) and all(h.payload["place_id"] in ids for h in hits),
          "filtered search returns only candidate places")
    check(all("hygiene" in h.payload["aspects"] for h in hits), "aspect filter respected")
    store.close()
    finish(conn)


def live_checks(conn, s, q) -> None:
    """Live (OpenStreetMap) data: every place real and located; the index complete."""
    n = q("SELECT COUNT(*) FROM places")
    check(n > 0, f"{n} places (import: python -m scripts.import_osm --replace)")
    check(q("SELECT COUNT(*) FROM places WHERE synthetic=1") == 0, "no synthetic places in the live DB")
    check(q("SELECT COUNT(*) FROM places WHERE lat IS NULL OR lon IS NULL") == 0, "every place has a position")
    print("  sources:", dict(Counter(r[0] for r in conn.execute("SELECT source FROM places"))))
    print("  known facts:", {"hours": q("SELECT COUNT(DISTINCT place_id) FROM opening_hours"),
                             "price": q("SELECT COUNT(*) FROM places WHERE price_per_meal_min IS NOT NULL"),
                             "diet tag": q("SELECT COUNT(*) FROM places WHERE diet_tags != '[]'")})
    print("== Qdrant ==", s.qdrant_dir)
    if read_meta(s.qdrant_dir) is None:
        check(False, "index built (run: python -m scripts.ingest)")
        return
    store = QdrantStore(s.qdrant_dir, s.qdrant_collection)
    check(store.count() == len(load_chunks(conn)), f"Qdrant has all {store.count()} chunks")
    store.close()


def finish(conn) -> None:
    conn.close()
    print(f"\n{'ALL CHECKS PASSED' if not FAILS else f'{len(FAILS)} CHECK(S) FAILED'}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
