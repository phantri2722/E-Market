"""Restore the demo database to a known state: empty schema, all migrations, catalog seed, demo accounts.

    uv run --locked --env-file .env python -m scripts.reset_demo --yes

Only databases named ``emarket`` or ending in ``_demo``/``_test`` are accepted, so the command cannot
wipe a production database by mistake. Rebuild the search index afterwards:

    uv run --locked --env-file .env python -m scripts.rebuild_search_index --embeddings
"""

import argparse
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from scripts import seed_demo_accounts

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "database" / "migrations"
SEED = ROOT / "database" / "seeds" / "demo_product_catalog.sql"


def main() -> int:
    parser = argparse.ArgumentParser(description="Reset the local demo database")
    parser.add_argument("--yes", action="store_true", help="Confirm that every table will be dropped")
    args = parser.parse_args()
    url = make_url(os.environ["DATABASE_URL"])
    if not (url.database == "emarket" or url.database.endswith(("_demo", "_test"))):
        print(f"Refusing to reset database {url.database!r}.", file=sys.stderr)
        return 2
    if not args.yes:
        print("Add --yes to drop and rebuild the demo database.", file=sys.stderr)
        return 2
    engine = create_engine(url, hide_parameters=True)
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        driver = connection.connection.driver_connection
        driver.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;", prepare=False)
        for migration in sorted(MIGRATIONS.glob("*.sql")):
            print(f"Applying {migration.name}")
            driver.execute(migration.read_text(encoding="utf-8"), prepare=False)
        print("Loading the catalog seed (3,000 products)")
        driver.execute(SEED.read_text(encoding="utf-8"), prepare=False)
    engine.dispose()
    seed_demo_accounts.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
