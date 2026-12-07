import argparse
import os

from backend.app.database import get_session_factory
from backend.discovery.search.backfill import backfill_embeddings
from backend.discovery.search.embeddings import MiniLMEncoder
from backend.discovery.search.index import rebuild_search_index


def main() -> int:
    parser = argparse.ArgumentParser(description="Rebuild the E-Market search index")
    parser.add_argument(
        "--embeddings", action="store_true",
        help="Download MiniLM if needed and backfill missing or changed product vectors",
    )
    args = parser.parse_args()
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        print("Set DATABASE_URL before building the keyword index.")
        return 1

    sessions = get_session_factory(database_url)
    with sessions.begin() as session:
        generation = rebuild_search_index(session)
    print(f"Rebuilt the keyword search projection at generation {generation}.")
    if args.embeddings:
        count = backfill_embeddings(sessions, MiniLMEncoder(download=True))
        print(f"Stored {count:,} new or updated MiniLM product vectors.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
