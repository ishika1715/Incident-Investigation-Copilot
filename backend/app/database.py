"""Engine, session and schema initialisation for SQLite."""

from collections.abc import Iterator
from pathlib import Path

from fastapi import Request
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings


def _is_memory(database: str | None) -> bool:
    return database in (None, "", ":memory:")


def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
    # SQLite ignores FOREIGN KEY clauses unless this is set on every connection.
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def create_db_engine(settings: Settings) -> Engine:
    """Create the engine lazily; no file is touched until :func:`init_db` or first connect."""
    kwargs: dict = {
        "echo": settings.database_echo,
        "connect_args": {"check_same_thread": False},
    }
    engine_url = settings.database_url
    if _is_memory(make_url(engine_url).database):
        # One shared connection, otherwise every new connection sees an empty database.
        kwargs["poolclass"] = StaticPool
    engine = create_engine(engine_url, **kwargs)
    event.listen(engine, "connect", _enable_sqlite_foreign_keys)
    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_db(engine: Engine) -> None:
    """Create the database file's directory and all tables. Safe to call repeatedly."""
    from app import models  # noqa: F401  (registers every model on Base.metadata)
    from app.models.base import Base

    database = engine.url.database
    if not _is_memory(database):
        Path(database).parent.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(engine)


def check_database(engine: Engine) -> bool:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError:
        return False


def get_db(request: Request) -> Iterator[Session]:
    """FastAPI dependency yielding a session bound to the app's engine."""
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()
