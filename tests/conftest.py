import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from backend.app.database import get_session, get_session_factory
from backend.app.main import app


@pytest.fixture
def catalog():
    test_url = os.environ.get("TEST_DATABASE_URL")
    if not test_url:
        pytest.skip("Set TEST_DATABASE_URL to a seeded PostgreSQL test database.")
    database = make_url(test_url).database
    local_database = make_url(os.environ["DATABASE_URL"]).database if "DATABASE_URL" in os.environ else "emarket"
    if not database or not database.endswith("_test") or database == local_database:
        pytest.fail("TEST_DATABASE_URL must point to a separate database ending in _test.")

    engine = get_session_factory(test_url).kw["bind"]
    with engine.connect() as connection, connection.begin() as transaction:
        def test_session():
            with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
                yield session

        app.dependency_overrides[get_session] = test_session
        try:
            with TestClient(app) as client, Session(
                bind=connection, join_transaction_mode="create_savepoint"
            ) as session:
                yield client, session
        finally:
            app.dependency_overrides.pop(get_session)
            transaction.rollback()
