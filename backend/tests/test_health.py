from datetime import datetime

from sqlalchemy import create_engine

from app import __version__


def test_health_ok(client, settings):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["version"] == __version__
    assert body["environment"] == "test"
    assert body["app_name"] == settings.app_name
    assert datetime.fromisoformat(body["timestamp"]).tzinfo is not None


def test_health_reports_degraded_when_database_unreachable(client, app):
    app.state.engine = create_engine("sqlite:////nonexistent-dir-iic/forbidden.db")
    response = client.get("/api/v1/health")
    assert response.status_code == 503
    assert response.json()["status"] == "degraded"
    assert response.json()["database"] == "unavailable"


def test_health_rejects_other_methods(client):
    assert client.post("/api/v1/health").status_code == 405


def test_health_is_documented_in_openapi(client):
    operation = client.get("/openapi.json").json()["paths"]["/api/v1/health"]["get"]
    assert {"200", "503"} <= operation["responses"].keys()
