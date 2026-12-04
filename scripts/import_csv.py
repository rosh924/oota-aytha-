"""Import a Google Form CSV export into the existing DB.

    python -m scripts.import_csv path\to\responses.csv [--dry-run] [--map header_map.json]

``--map`` is a JSON object {"<exact CSV header>": "<canonical field>"} for headers the
alias table does not recognise. Run ``python -m scripts.ingest`` afterwards to re-index.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.config import get_settings
from app.data.db import connect, init_db
from app.data.importers.gform_csv import import_csv


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("csv", type=Path)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--map", type=Path, help="JSON header override")
    args = ap.parse_args()
    override = json.loads(args.map.read_text(encoding="utf-8")) if args.map else None
    conn = connect(get_settings().db_file)
    init_db(conn)
    rep = import_csv(conn, args.csv, override, dry_run=args.dry_run)
    print(f"rows={rep.rows} created={rep.places_created} merged={rep.places_merged} "
          f"docs_added={rep.docs_added} menu_docs={rep.menu_docs}"
          + ("  (dry run, nothing written)" if args.dry_run else ""))
    for label, items in (("unmapped headers", rep.unmapped_headers), ("errors", rep.errors),
                         ("warnings", rep.warnings)):
        if items:
            print(f"{label}:")
            for x in items:
                print("  -", x)
    conn.close()


if __name__ == "__main__":
    main()
