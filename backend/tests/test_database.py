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
