"""Engine, session and schema initialisation for SQLite."""

from collections.abc import Iterator
from pathlib import Path
import re

from fastapi import Request
from sqlalchemy import Engine, create_engine, event, inspect, text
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


_CHECK_TOKEN = re.compile(r"\s+|'(?:''|[^'])*'|[A-Za-z_][A-Za-z0-9_]*|<>|!=|<=|>=|[=<>(),]")
_CHECK_KEYWORDS = {"AND", "IN", "IS", "NOT", "NULL", "OR", "OUTCOME"}
_CHECK_OPERATORS = {"<", "<=", "=", ">", ">=", "!=", "<>"}


def _check_accepts_outcome(engine: Engine, expression: str, outcome: str) -> bool:
    """Evaluate a restricted CHECK expression without executing schema-provided SQL.

    Only the outcome column, boolean/comparison operators, parentheses, commas, NULL,
    and single-quoted string literals are accepted. Literals and the candidate are
    bound parameters; unsupported syntax fails closed.
    """
    translated: list[str] = []
    parameters: dict[str, str] = {"candidate_outcome": outcome}
    position = 0
    literal_number = 0
    while position < len(expression):
        match = _CHECK_TOKEN.match(expression, position)
        if match is None:
            return False
        token = match.group(0)
        position = match.end()
        if token.isspace():
            continue
        if token.startswith("'"):
            name = f"check_literal_{literal_number}"
            literal_number += 1
            parameters[name] = token[1:-1].replace("''", "'")
            translated.append(f":{name}")
        elif token[0].isalpha() or token[0] == "_":
            keyword = token.upper()
            if keyword not in _CHECK_KEYWORDS:
                return False
            translated.append("outcome" if keyword == "OUTCOME" else keyword)
        else:
            if token not in _CHECK_OPERATORS and token not in {"(", ")", ","}:
                return False
            translated.append(token)

    if not translated:
        return False
    safe_expression = " ".join(translated)
    try:
        with engine.connect() as connection:
            accepted = connection.execute(
                text(
                    f"SELECT COALESCE(({safe_expression}), 0) "
                    "FROM (SELECT :candidate_outcome AS outcome)"
                ),
                parameters,
            ).scalar_one()
        return bool(accepted)
    except Exception:
        return False


def _check_analysis_outcome_compatibility(engine: Engine) -> None:
    """Reject an existing SQLite schema that cannot store the current analysis outcomes.

    Never connect to a missing database path here: SQLite would create the file merely by
    connecting. Fresh and empty databases are left for ``create_all`` below.
    """
    database = engine.url.database
    if _is_memory(database) or not database or not Path(database).is_file():
        return

    inspector = inspect(engine)
    if "analysis_runs" not in inspector.get_table_names():
        return

    outcome_checks = [
        constraint
        for constraint in inspector.get_check_constraints("analysis_runs")
        if constraint.get("name") == "ck_analysis_runs_outcome"
    ]
    if (
        len(outcome_checks) == 1
        and _check_accepts_outcome(engine, outcome_checks[0].get("sqltext") or "", "inconclusive")
    ):
        return

    raise RuntimeError(
        "Database schema is incompatible with investigation engine 1.2.0: "
        "analysis_runs.outcome does not have a verified CHECK constraint that accepts "
        "'inconclusive'. No migration was attempted. Use the earlier application version "
        "with this database or configure a new SQLite database."
    )


def init_db(engine: Engine) -> None:
    """Create the database file's directory and all tables. Safe to call repeatedly."""
    from app import models  # noqa: F401  (registers every model on Base.metadata)
    from app.models.base import Base

    _check_analysis_outcome_compatibility(engine)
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
