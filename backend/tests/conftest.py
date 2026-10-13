from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import create_db_engine, create_session_factory, init_db
from app.main import create_app


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    # _env_file=None keeps a developer's backend/.env from leaking into tests.
    return Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
    )


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:  # `with` runs the lifespan (database init)
        yield test_client


@pytest.fixture
def engine(settings: Settings) -> Iterator[Engine]:
    engine = create_db_engine(settings)
    init_db(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with create_session_factory(engine)() as session:
        yield session


# --- Stage 2 helpers ----------------------------------------------------------

import json  # noqa: E402

INCIDENT_PAYLOAD = {
    "title": "Checkout payments timing out",
    "severity": "sev1",
    "primary_service": "payments-api",
    "detected_at": "2026-09-14T14:06:00Z",
}


def make_record(**overrides) -> dict:
    record = {
        "timestamp": "2026-09-14T14:02:05Z",
        "service": "payments-api",
        "event_type": "log",
        "severity": "error",
        "message": "Timeout acquiring DB connection after 5000 ms",
    }
    record.update(overrides)
    return {k: v for k, v in record.items() if v is not None}


def post_json(client, incident_id: int, body, **params):
    content = body if isinstance(body, bytes) else json.dumps(body).encode()
    return client.post(
        f"/api/v1/incidents/{incident_id}/imports",
        content=content,
        params=params,
        headers={"Content-Type": "application/json"},
    )


def post_csv(client, incident_id: int, text: str | bytes, **params):
    return client.post(
        f"/api/v1/incidents/{incident_id}/imports",
        content=text.encode() if isinstance(text, str) else text,
        params=params,
        headers={"Content-Type": "text/csv"},
    )


@pytest.fixture
def incident(client) -> dict:
    response = client.post("/api/v1/incidents", json=INCIDENT_PAYLOAD)
    assert response.status_code == 201, response.text
    return response.json()
