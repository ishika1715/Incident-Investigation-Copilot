from fastapi.testclient import TestClient

from app.services import incidents as incident_service


def test_unexpected_errors_return_generic_500_without_internals(app, monkeypatch):
    def explode(*_args, **_kwargs):
        raise RuntimeError("database at /Users/secret/path/app.db exploded")

    monkeypatch.setattr(incident_service, "list_incidents", explode)
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/api/v1/incidents")
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert "secret" not in response.text and "Traceback" not in response.text


def test_validation_errors_do_not_echo_input(client):
    response = client.get("/api/v1/incidents", params={"page": "<script>alert(1)</script>"})
    assert response.status_code == 422
    assert "<script>" not in response.text
