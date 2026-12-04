"""Import real food places around the campus from OpenStreetMap into the live DB.

    python -m scripts.import_osm --dry-run                  # fetch + show what would be imported
    python -m scripts.import_osm --replace                  # replace all places with OSM places
    python -m scripts.import_osm --from-file data/osm/christ_central.json --replace   # offline, from a snapshot

Every fetch is saved to data/osm/<campus>.json, so an import can be repeated without hitting the
public Overpass servers again. User profiles and campuses are kept by --replace; places, hours,
menus, plans and documents are removed first. Rebuild the vector index afterwards (stop the web
server first, it locks the embedded Qdrant folder):

    python -m scripts.ingest

Map data © OpenStreetMap contributors (ODbL).
"""

from __future__ import annotations

import argparse
import json
import logging
from collections import Counter
from pathlib import Path

from app.config import get_settings
from app.data.db import connect, transaction
from app.data.importers.osm import ATTRIBUTION, build_query, fetch, load_snapshot, to_places
from app.data.repository import upsert_place

CHILD_TABLES = ("documents", "menu_items", "meal_plans", "opening_hours")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--radius", type=int, default=2000, help="metres around the campus (default 2000)")
    ap.add_argument("--campus", help="campus id (default: settings.default_campus)")
    ap.add_argument("--from-file", type=Path, help="use a saved Overpass JSON instead of fetching")
    ap.add_argument("--replace", action="store_true", help="delete existing places first")
    ap.add_argument("--dry-run", action="store_true", help="parse and report, write nothing")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    s = get_settings()
    campus_id = a.campus or s.default_campus
    conn = connect(s.db_file)
    row = conn.execute("SELECT lat, lon, name FROM campuses WHERE id=?", (campus_id,)).fetchone()
    if row is None:
        raise SystemExit(f"unknown campus {campus_id!r}")
    campus = (row["lat"], row["lon"])

    if a.from_file:
        data = load_snapshot(a.from_file)
        print(f"Loaded snapshot {a.from_file}")
    else:
        print(f"Fetching OpenStreetMap places within {a.radius} m of {row['name']}...")
        data = fetch(build_query(*campus, a.radius))
        snap = s.resolve(Path("data/osm")) / f"{campus_id}.json"
        snap.parent.mkdir(parents=True, exist_ok=True)
        snap.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        print(f"Saved snapshot -> {snap}")

    res = to_places(data, campus, a.radius)
    have = Counter()
    for p in res.places:
        have["places"] += 1
        have["with hours"] += bool(p.hours)
        have["with diet tag"] += bool(p.diet_tags)
        have["with cuisine note"] += bool(p.documents)
    print(f"Parsed: {dict(have)}; skipped: {dict(res.skipped)}")
    print(f"Areas: {', '.join(res.areas) or '(none found)'}")
    print(f"Types: {dict(Counter(p.type.value for p in res.places))}")
    if a.dry_run:
        for p in res.places[:15]:
            print(f"  - {p.name} · {p.type.value} · {p.area} · hours={[f'{h.opens}-{h.closes}' for h in p.hours]} diet={p.diet_tags}")
        conn.close()
        return

    with transaction(conn):
        if a.replace:
            for t in CHILD_TABLES:
                conn.execute(f"DELETE FROM {t}")
            conn.execute("DELETE FROM places")
        created = merged = docs = 0
        for p in res.places:
            r = upsert_place(conn, p)
            created += r.created
            merged += not r.created
            docs += r.docs_added
    total, synth = conn.execute("SELECT count(*), coalesce(sum(synthetic), 0) FROM places").fetchone()
    print(f"Imported: {created} new, {merged} merged, {docs} listing notes. DB now has {total} places "
          f"({synth} synthetic). {ATTRIBUTION}.")
    print("Next: stop the web server, then: python -m scripts.ingest")
    conn.close()


if __name__ == "__main__":
    main()
