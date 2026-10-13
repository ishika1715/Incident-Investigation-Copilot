from tests.conftest import INCIDENT_PAYLOAD


def create(client, **overrides):
    response = client.post("/api/v1/incidents", json={**INCIDENT_PAYLOAD, **overrides})
    assert response.status_code == 201, response.text
    return response.json()


def test_create_incident_assigns_reference_and_normalises_service(client):
    body = create(client, title="  Checkout down ", primary_service=" Payments_API ")
    assert body["reference"] == "INC-0001"
    assert body["title"] == "Checkout down"
    assert body["primary_service_name"] == "payments-api"
    assert body["status"] == "open"
    assert body["evidence_count"] == 0
    assert body["detected_at"] == "2026-09-14T14:06:00Z"
    assert create(client)["reference"] == "INC-0002"
    services = client.get("/api/v1/services").json()
    assert [s["name"] for s in services] == ["payments-api"]  # reused, not duplicated


def test_create_incident_converts_offsets_to_utc(client):
    body = create(client, detected_at="2026-09-14T19:36:00+05:30")
    assert body["detected_at"] == "2026-09-14T14:06:00Z"


def test_create_incident_validation_errors_are_clean(client):
    response = client.post(
        "/api/v1/incidents",
        json={"title": "", "severity": "sev9", "detected_at": "2026-09-14T14:06:00", "reference": "INC-9"},
    )
    assert response.status_code == 422
    body = response.json()
    assert body["detail"] == "Request validation failed"
    locations = {e["location"] for e in body["errors"]}
    assert {"body.title", "body.severity", "body.detected_at", "body.reference"} <= locations
    assert all(set(e) == {"location", "message"} for e in body["errors"])  # no echoed input
    assert "Traceback" not in response.text


def test_create_incident_rejects_resolution_before_detection(client):
    response = client.post(
        "/api/v1/incidents", json={**INCIDENT_PAYLOAD, "resolved_at": "2026-09-14T13:00:00Z"}
    )
    assert response.status_code == 422
    assert "resolved_at must not be earlier than detected_at" in response.text


def test_create_incident_rejects_invalid_service_name(client):
    response = client.post("/api/v1/incidents", json={**INCIDENT_PAYLOAD, "primary_service": "pay$"})
    assert response.status_code == 422


def test_get_incident_and_unknown_incident(client, incident):
    assert client.get(f"/api/v1/incidents/{incident['id']}").json() == incident
    response = client.get("/api/v1/incidents/999")
    assert response.status_code == 404
    assert response.json() == {"detail": "incident 999 not found"}
    assert client.get("/api/v1/incidents/abc").status_code == 422
    assert client.get("/api/v1/incidents/0").status_code == 422


def _seed_incidents(client):
    create(client, title="Payments down", severity="sev1", status="investigating",
           primary_service="payments-api", detected_at="2026-09-01T10:00:00Z")
    create(client, title="Slow search", severity="sev3", status="resolved",
           primary_service="search", detected_at="2026-09-05T10:00:00Z", summary="Elevated p99 for 100% of queries")
    create(client, title="Orders 5xx", severity="sev2", status="open",
           primary_service="orders-service", detected_at="2026-09-10T10:00:00Z")
    create(client, title="Payments retry storm", severity="sev2", status="resolved",
           primary_service="payments-api", detected_at="2026-09-12T10:00:00Z")


def titles(response):
    assert response.status_code == 200, response.text
    return [i["title"] for i in response.json()["items"]]


def test_list_incidents_newest_first_with_pagination(client):
    _seed_incidents(client)
    first = client.get("/api/v1/incidents", params={"page_size": 3}).json()
    assert [i["title"] for i in first["items"]] == ["Payments retry storm", "Orders 5xx", "Slow search"]
    assert (first["total"], first["page"], first["page_size"], first["pages"]) == (4, 1, 3, 2)
    second = client.get("/api/v1/incidents", params={"page_size": 3, "page": 2}).json()
    assert [i["title"] for i in second["items"]] == ["Payments down"]
    beyond = client.get("/api/v1/incidents", params={"page_size": 3, "page": 5}).json()
    assert beyond["items"] == [] and beyond["total"] == 4


def test_list_incidents_filters(client):
    _seed_incidents(client)
    get = lambda **p: titles(client.get("/api/v1/incidents", params=p))  # noqa: E731
    assert get(status="resolved") == ["Payments retry storm", "Slow search"]
    assert get(status=["open", "investigating"]) == ["Orders 5xx", "Payments down"]
    assert get(severity="sev2") == ["Payments retry storm", "Orders 5xx"]
    assert get(service="Payments API") == ["Payments retry storm", "Payments down"]
    assert get(service="unknown-service") == []
    assert get(q="PAYMENTS") == ["Payments retry storm", "Payments down"]
    assert get(q="100%") == ["Slow search"]  # LIKE wildcards are escaped
    assert get(q="inc-0003") == ["Orders 5xx"]
    assert get(detected_from="2026-09-05T10:00:00Z", detected_to="2026-09-10T10:00:00Z") == [
        "Orders 5xx", "Slow search"
    ]
    assert get(severity="sev2", status="open") == ["Orders 5xx"]


def test_list_incidents_rejects_bad_filters(client):
    for params in (
        {"status": "unknown"},
        {"severity": "sev0"},
        {"page": 0},
        {"page_size": 101},
        {"detected_from": "2026-09-05T10:00:00"},  # naive
        {"detected_from": "2026-09-10T00:00:00Z", "detected_to": "2026-09-01T00:00:00Z"},
    ):
        assert client.get("/api/v1/incidents", params=params).status_code == 422, params
