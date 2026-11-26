import pytest
from sqlalchemy import inspect, text

from app.database import create_db_engine, init_db
from app.models import Base

EXPECTED_TABLES = {
    "analysis_runs",
    "services",
    "incidents",
    "evidence_events",
    "evidence_imports",
    "hypotheses",
    "hypothesis_evidence",
    "investigation_reports",
}


def test_init_db_creates_all_tables(engine):
    assert set(inspect(engine).get_table_names()) == EXPECTED_TABLES
    assert set(Base.metadata.tables) == EXPECTED_TABLES


def test_init_db_is_idempotent(engine, session):
    init_db(engine)
    init_db(engine)
    assert set(inspect(engine).get_table_names()) == EXPECTED_TABLES


def test_foreign_keys_are_enforced_on_every_connection(engine):
    for _ in range(3):
        with engine.connect() as connection:
            assert connection.execute(text("PRAGMA foreign_keys")).scalar() == 1


def test_expected_indexes_exist(engine):
    inspector = inspect(engine)

    def index_columns(table):
        return {tuple(ix["column_names"]) for ix in inspector.get_indexes(table)}

    assert ("status", "severity") in index_columns("incidents")
    assert ("detected_at",) in index_columns("incidents")
    assert ("primary_service_id",) in index_columns("incidents")
    assert ("incident_id", "occurred_at") in index_columns("evidence_events")
    assert ("service_id", "occurred_at") in index_columns("evidence_events")
    assert ("incident_id", "status") in index_columns("hypotheses")
    assert ("evidence_event_id",) in index_columns("hypothesis_evidence")
    assert ("incident_id",) in index_columns("investigation_reports")
    assert ("correlation_id",) in index_columns("evidence_events")
    assert ("import_id",) in index_columns("evidence_events")
    assert ("incident_id", "content_sha256") in index_columns("evidence_imports")


def test_foreign_keys_are_declared(engine):
    inspector = inspect(engine)
    link_fks = {
        (tuple(fk["constrained_columns"]), fk["referred_table"])
        for fk in inspector.get_foreign_keys("hypothesis_evidence")
    }
    assert (("hypothesis_id", "incident_id"), "hypotheses") in link_fks
    assert (("evidence_event_id", "incident_id"), "evidence_events") in link_fks


def test_in_memory_database_shares_one_connection(settings):
    engine = create_db_engine(settings.model_copy(update={"database_url": "sqlite://"}))
    init_db(engine)
    with engine.connect() as connection:
        assert "incidents" in inspect(connection).get_table_names()
    engine.dispose()


def test_existing_legacy_outcome_constraint_is_rejected_without_schema_changes(tmp_path, settings):
    database_path = tmp_path / "legacy.db"
    legacy_engine = create_db_engine(settings.model_copy(update={"database_url": f"sqlite:///{database_path}"}))
    try:
        with legacy_engine.begin() as connection:
            connection.execute(text(
                "CREATE TABLE analysis_runs ("
                "id INTEGER PRIMARY KEY, outcome VARCHAR(32) NOT NULL, "
                "CONSTRAINT ck_analysis_runs_outcome CHECK "
                "(outcome IN ('hypotheses_ranked', 'insufficient_evidence')))"
            ))
            original_sql = connection.execute(
                text("SELECT sql FROM sqlite_master WHERE name = 'analysis_runs'")
            ).scalar_one()

        with pytest.raises(RuntimeError, match="incompatible.*No migration was attempted"):
            init_db(legacy_engine)

        with legacy_engine.connect() as connection:
            assert connection.execute(
                text("SELECT sql FROM sqlite_master WHERE name = 'analysis_runs'")
            ).scalar_one() == original_sql
            assert inspect(connection).get_table_names() == ["analysis_runs"]
    finally:
        legacy_engine.dispose()


def test_misleading_outcome_constraint_is_rejected_without_schema_changes(tmp_path, settings):
    database_path = tmp_path / "misleading.db"
    engine = create_db_engine(settings.model_copy(update={"database_url": f"sqlite:///{database_path}"}))
    try:
        with engine.begin() as connection:
            connection.execute(text(
                "CREATE TABLE analysis_runs ("
                "id INTEGER PRIMARY KEY, outcome VARCHAR(32) NOT NULL, "
                "CONSTRAINT ck_analysis_runs_outcome CHECK "
                "(outcome IN ('hypotheses_ranked', 'insufficient_evidence', 'inconclusive') "
                "AND outcome <> 'inconclusive'))"
            ))
            original_sql = connection.execute(
                text("SELECT sql FROM sqlite_master WHERE name = 'analysis_runs'")
            ).scalar_one()

        with pytest.raises(RuntimeError, match="incompatible.*No migration was attempted"):
            init_db(engine)

        with engine.connect() as connection:
            assert connection.execute(
                text("SELECT sql FROM sqlite_master WHERE name = 'analysis_runs'")
            ).scalar_one() == original_sql
            assert inspect(connection).get_table_names() == ["analysis_runs"]
    finally:
        engine.dispose()


def test_empty_existing_database_file_initializes(settings, tmp_path):
    database_path = tmp_path / "empty.db"
    database_path.touch()
    engine = create_db_engine(settings.model_copy(update={"database_url": f"sqlite:///{database_path}"}))
    try:
        init_db(engine)
        assert set(inspect(engine).get_table_names()) == EXPECTED_TABLES
    finally:
        engine.dispose()
