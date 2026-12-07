import os
from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.exc import DBAPIError, OperationalError, TimeoutError, UnboundExecutionError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


class DatabaseUnavailable(Exception):
    pass


@lru_cache(maxsize=1)
def get_session_factory(database_url: str) -> sessionmaker[Session]:
    engine = create_engine(
        database_url,
        hide_parameters=True,
        pool_pre_ping=True,
        pool_timeout=3,
        connect_args={"connect_timeout": 3, "options": "-c statement_timeout=3000"},
    )
    return sessionmaker(engine)


def get_session() -> Iterator[Session]:
    database_url = os.environ.get("DATABASE_URL")
    # Let request validation finish before a catalog query requires a configured database.
    session = get_session_factory(database_url)() if database_url else Session()
    try:
        with session:
            yield session
    except UnboundExecutionError as exc:
        if not database_url:
            raise DatabaseUnavailable from exc
        raise
    except TimeoutError as exc:
        raise DatabaseUnavailable from exc
    except DBAPIError as exc:
        sqlstate = getattr(exc.orig, "sqlstate", None)
        if (
            exc.connection_invalidated
            or (isinstance(exc, OperationalError) and sqlstate is None)
            or (sqlstate and (sqlstate.startswith("08") or sqlstate in {"57014", "57P01", "57P02", "57P03"}))
        ):
            raise DatabaseUnavailable from exc
        raise
