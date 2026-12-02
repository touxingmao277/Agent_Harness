"""SQLAlchemy engine and session helpers for the test ERP."""
from collections.abc import Generator
from pathlib import Path

from fastapi import Request
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import Session, sessionmaker

from .config import DEFAULT_DATABASE_URL


def create_database_engine(database_url: str = DEFAULT_DATABASE_URL) -> Engine:
    parsed_url = make_url(database_url)
    if parsed_url.drivername.startswith("sqlite") and parsed_url.database not in (None, ":memory:"):
        Path(parsed_url.database).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
    is_sqlite = parsed_url.drivername.startswith("sqlite")
    connect_args = {"check_same_thread": False} if is_sqlite else {}
    if is_sqlite and parsed_url.database in (None, ":memory:"):
        engine = create_engine(database_url, connect_args=connect_args, poolclass=StaticPool)
    else:
        engine = create_engine(database_url, connect_args=connect_args)

    if database_url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def session_dependency(factory: sessionmaker[Session]):
    def get_session() -> Generator[Session, None, None]:
        session = factory()
        try:
            yield session
        finally:
            session.close()

    return get_session


def request_session(request: Request) -> Generator[Session, None, None]:
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()
