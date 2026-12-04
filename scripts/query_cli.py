"""Test retrieval from the command line: hard filters first, then hybrid evidence search.

Examples (PowerShell):
    python -m scripts.query_cli "hygienic dinner" --diet jain --budget 100 --open-at 21:30 --boost hygiene
    python -m scripts.query_cli "monthly mess plan worth it" --type mess --plan --max-monthly 4000
    python -m scripts.query_cli "people got sick after eating" --no-filter --compare
    python -m scripts.query_cli            # interactive: type queries, filters from flags stay fixed
"""

from __future__ import annotations

import argparse
import logging
import textwrap

from app.config import get_settings
from app.core.enums import DietReq, Meal, PlaceType
from app.core.schemas import PlaceFilters
from app.core.timeutils import parse_time
from app.data.db import connect
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.place_search import SOFT_CONSTRAINTS, search_places


def build_filters(a: argparse.Namespace) -> PlaceFilters:
    return PlaceFilters(
        diet=a.diet, budget_per_meal=a.budget,
        open_at=parse_time(a.open_at) if a.open_at else None, meal=a.meal,
        place_types=a.type or [], max_distance_km=a.max_km or None,
        needs_monthly_plan=a.plan, max_monthly_price=a.max_monthly,
    )


def show_places(res) -> None:
    print(f"\n== Places: {res.matched} pass / {res.considered} considered (showing {len(res.places)}); "
          f"failing per constraint: {res.excluded or '-'}")
    for p in res.places:
        plans = "; ".join(f"{x.meals_per_day}/day Rs{x.monthly_price:.0f}" for x in p.plans)
        price = f"from Rs{p.effective_price:.0f}" if p.effective_price is not None else "price unknown"
        print(f"  #{p.id:<3} {p.name[:34]:34s} {p.type:10s} {p.distance_km:>4} km  "
              f"{price}  {', '.join(p.hours)}" + (f"  plans: {plans}" if plans else ""))
    if res.near_misses:
        print("  near misses (fail one constraint; only 'soft' ones may be relaxed):")
        soft_first = sorted(res.near_misses, key=lambda n: n.failed not in SOFT_CONSTRAINTS)
        for n in soft_first[:6]:
            kind = "soft" if n.failed in SOFT_CONSTRAINTS else "hard"
            print(f"    - {n.place.name} [{n.failed}, {kind}]  {n.place.distance_km} km, "
                  f"from Rs{n.place.effective_price}, {', '.join(n.place.hours)}")


def show_hits(hits, title: str) -> None:
    print(f"\n== Evidence ({title}): {len(hits)} chunks")
    for h in hits:
        ranks = " ".join(f"{k}#{v}" for k, v in h.ranks.items())
        meta = f"{h.payload['doc_type']}, {h.payload['sentiment']}, {'/'.join(h.payload['aspects'])}"
        print(f"  [{h.chunk_id}] {h.payload['place_name']}  rrf={h.score:.4f}  ({ranks})  <{meta}>")
        print(textwrap.indent(textwrap.fill(h.text, 100), "      "))


def compare(r: HybridRetriever, query: str, place_ids, a) -> None:
    cols = {m: r.search(query, place_ids=place_ids, k=a.k, boost_aspects=a.boost, mode=m)
            for m in ("bm25", "dense", "hybrid")}
    print(f"\n== Compare top-{a.k}: {query!r}")
    print(f"  {'rank':4s} " + "".join(f"{m:34s}" for m in cols))
    for i in range(a.k):
        row = []
        for hits in cols.values():
            row.append(f"{hits[i].chunk_id} {hits[i].payload['place_name'][:24]}" if i < len(hits) else "")
        print(f"  {i + 1:<4d} " + "".join(f"{c:34s}" for c in row))


def run(r: HybridRetriever, conn, query: str, a: argparse.Namespace) -> None:
    place_ids = None
    if not a.no_filter:
        res = search_places(conn, build_filters(a))
        show_places(res)
        place_ids = [p.id for p in res.places]
    if a.compare:
        compare(r, query, place_ids, a)
        return
    if a.by_place and place_ids:
        for pid, hs in r.search_by_place(query, place_ids, a.k_per_place, boost_aspects=a.boost,
                                         doc_types=a.doc_type, mode=a.mode).items():
            show_hits(hs, f"place #{pid}")
        return
    hits = r.search(query, place_ids=place_ids, k=a.k, k_per_place=a.k_per_place,
                    boost_aspects=a.boost, doc_types=a.doc_type, mode=a.mode)
    show_hits(hits, a.mode)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("query", nargs="?", help="omit for interactive mode")
    ap.add_argument("--diet", choices=[d.value for d in DietReq], default="any")
    ap.add_argument("--budget", type=float, help="max price per meal (Rs)")
    ap.add_argument("--open-at", help='e.g. "21:30" or "9:30 PM"')
    ap.add_argument("--meal", choices=[m.value for m in Meal])
    ap.add_argument("--type", action="append", choices=[t.value for t in PlaceType])
    ap.add_argument("--max-km", type=float, default=2.0, help="0 = no distance limit")
    ap.add_argument("--plan", action="store_true", help="needs a monthly plan")
    ap.add_argument("--max-monthly", type=float)
    ap.add_argument("--boost", action="append", choices=["taste", "hygiene", "portion", "value", "service"])
    ap.add_argument("--doc-type", action="append", choices=["review", "tip", "menu_text"])
    ap.add_argument("--mode", choices=["hybrid", "bm25", "dense"], default="hybrid")
    ap.add_argument("--k", type=int, default=8)
    ap.add_argument("--k-per-place", type=int, default=3)
    ap.add_argument("--no-filter", action="store_true", help="skip place search, search all chunks")
    ap.add_argument("--compare", action="store_true", help="bm25 vs dense vs hybrid side by side")
    ap.add_argument("--by-place", action="store_true", help="top --k-per-place chunks for every candidate")
    a = ap.parse_args()
    logging.getLogger("httpx").setLevel(logging.WARNING)

    s = get_settings()
    conn = connect(s.db_file)
    r = HybridRetriever.from_settings(conn, s)
    try:
        if a.query:
            run(r, conn, a.query, a)
        else:
            print("Interactive mode. Empty line to quit.")
            while q := input("\nquery> ").strip():
                run(r, conn, q, a)
    finally:
        r.close()
        conn.close()


if __name__ == "__main__":
    main()
