import os
from datetime import UTC, datetime

from backend.app.database import get_session_factory
from backend.discovery.homepage.profile_queries import initialize_profiles


def main() -> None:
    with get_session_factory(os.environ["DATABASE_URL"]).begin() as session:
        initialize_profiles(session, datetime.now(UTC))


if __name__ == "__main__":
    main()
