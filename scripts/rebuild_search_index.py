import os

from backend.app.database import get_session_factory
from backend.discovery.search.index import rebuild_search_index


def main() -> int:
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        print("Set DATABASE_URL before building the keyword index.")
        return 1

    with get_session_factory(database_url).begin() as session:
        generation = rebuild_search_index(session)
    print(f"Rebuilt the keyword search projection at generation {generation}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
