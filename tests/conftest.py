import os
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema

from backend.app.database import get_session, get_session_factory
from backend.app.main import app
from backend.messaging.rabbitmq import (
    SEARCH_DEAD_LETTER_QUEUE, SEARCH_QUEUE, ConfirmedPublisher, connect, declare_topology,
)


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


MIGRATIONS = Path(__file__).resolve().parents[1] / "database" / "migrations"


@pytest.fixture
def event_sessions():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run isolated PostgreSQL tests.")
    url = make_url(url)
    local_database = make_url(os.environ["DATABASE_URL"]).database if "DATABASE_URL" in os.environ else "emarket"
    if not url.database or not url.database.endswith("_test") or url.database == local_database:
        pytest.fail("TEST_DATABASE_URL must point to a separate database ending in _test.")

    schema = "integration_" + uuid4().hex
    engine = create_engine(url, hide_parameters=True)
    scoped = create_engine(url, hide_parameters=True, connect_args={"options": f"-c search_path={schema}"})
    with engine.begin() as connection:
        connection.execute(CreateSchema(schema))
    try:
        with scoped.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            driver = connection.connection.driver_connection
            for migration in sorted(MIGRATIONS.glob("*.sql")):
                driver.execute(migration.read_text(encoding="utf-8"), prepare=False)
        yield sessionmaker(scoped)
    finally:
        scoped.dispose()
        with engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        engine.dispose()


@pytest.fixture
def broker():
    url = os.environ.get("TEST_AMQP_URL")
    if not url:
        pytest.skip("Set TEST_AMQP_URL to an isolated RabbitMQ virtual host ending in _test.")
    test_vhost = unquote(urlsplit(url).path).lstrip("/")
    app_vhost = unquote(urlsplit(os.environ.get("AMQP_URL", "amqp://127.0.0.1/%2F")).path).lstrip("/")
    if not test_vhost.endswith("_test") or test_vhost == app_vhost:
        pytest.fail("TEST_AMQP_URL must point to a separate RabbitMQ virtual host ending in _test.")
    with connect(url) as connection:
        channel = connection.channel()
        declare_topology(channel)
        for queue in (SEARCH_QUEUE, SEARCH_DEAD_LETTER_QUEUE):
            channel.queue_purge(queue)
        yield channel, ConfirmedPublisher(channel)


@pytest.fixture(autouse=True)
def fresh_process_guards(monkeypatch):
    """Rate-limit windows and circuit breakers are per-process state; start every test from zero."""
    from backend.app import circuit_breaker, rate_limit

    monkeypatch.setattr(rate_limit, "_windows", {})
    for breaker in circuit_breaker.REGISTRY.values():
        breaker.reset()
