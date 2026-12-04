"""Create a fresh SQLite DB and load the synthetic seed.

    python -m scripts.seed_db            # reset DB + load seed
    python -m scripts.seed_db --regen    # also regenerate the seed JSON first
    python -m scripts.seed_db --demo     # write the demo dataset to data/demo (used by the eval)
"""

from __future__ import annotations

import argparse

from app.config import get_settings
from app.data.db import reset_db
from app.data.seed import generate
from app.data.seed.load import load_seed


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--regen", action="store_true", help="regenerate synthetic_places.json first")
    ap.add_argument("--demo", action="store_true", help="write the demo dataset (data/demo) instead of the live DB")
    args = ap.parse_args()
    if args.regen:
        generate.main()
    s = get_settings()
    db = (s.demo() if args.demo else s).db_file
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = reset_db(db)
    print(f"DB reset at {db}")
    print(load_seed(conn))
    conn.close()


if __name__ == "__main__":
    main()
