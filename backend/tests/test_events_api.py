import pytest

from tests.conftest import make_record, post_json

RECORDS = [
    make_record(timestamp="2026-09-14T14:04:00Z", service="payments-api", event_type="alert", severity="critical",
                message="ALERT high error rate", event_id="ALRT-1"),
    make_record(timestamp="2026-09-14T14:02:05Z", service="payments-api", severity="error",
                message="Timeout acquiring DB connection", correlation_id="pay-1"),
    make_record(timestamp="2026-09-14T14:02:07Z", service="checkout-web", severity="error",
                message="Upstream payments-api timed out", correlation_id="pay-1"),
    make_record(timestamp="2026-09-14T14:01:10Z", service="payments-api", severity="warning",
                message="Pool exhausted, waiters=31"),
    make_record(timestamp="2026-09-14T13:55:00Z", service="payments-db", event_type="metric", severity="info",
                message="Pool usage 62%"),
    make_record(timestamp="2026-09-14T14:09:00Z", service="payments-api", event_type="config_change",
                severity="info", message="Pool size restored to 200"),
    make_record(timestamp="2026-09-14T14:02:40Z", service="payments-api", severity="error",
                message="Timeout acquiring DB connection", correlation_id="pay-2"),
    make_record(timestamp="2026-09-14T14:06:00Z", service=None, event_type="ticket", severity="debug",
                message="Customer report: payment failed"),
]
CHRONOLOGICAL = [
    "Pool usage 62%",
    "Pool exhausted, waiters=31",
    "Timeout acquiring DB connection",
    "Upstream payments-api timed out",
    "Timeout acquiring DB connection",
    "ALERT high error rate",
    "Customer report: payment failed",
    "Pool size restored to 200",
]


@pytest.fixture
def loaded(client, incident):
    assert post_json(client, incident["id"], RECORDS).status_code == 201
    return incident["id"]


def messages(response):
    assert response.status_code == 200, response.text
    return [e["message"] for e in response.json()["items"]]


def search(client, incident_id, **params):
    return client.get(f"/api/v1/incidents/{incident_id}/events", params={"page_size": 100, **params})


def test_events_default_to_chronological_order(client, loaded):
    assert messages(search(client, loaded)) == CHRONOLOGICAL
    assert messages(search(client, loaded, order="desc")) == CHRONOLOGICAL[::-1]


def test_pagination(client, loaded):
    pages = [search(client, loaded, page=n, page_size=3).json() for n in (1, 2, 3, 4)]
    assert [p["total"] for p in pages] == [8, 8, 8, 8]
    assert [p["pages"] for p in pages] == [3, 3, 3, 3]
    assert [len(p["items"]) for p in pages] == [3, 3, 2, 0]
    assert [e["message"] for p in pages for e in p["items"]] == CHRONOLOGICAL
    ids = [e["id"] for p in pages for e in p["items"]]
    assert len(ids) == len(set(ids))  # no overlap between pages


def test_pagination_bounds(client, loaded):
    for params in ({"page": 0}, {"page": -1}, {"page_size": 0}, {"page_size": 101}, {"page": "x"}):
        response = search(client, loaded, **params)
        assert response.status_code == 422, params
        assert response.json()["errors"][0]["location"].startswith("query.")
    assert search(client, loaded, page_size=100).status_code == 200


def test_filter_by_service(client, loaded):
    assert messages(search(client, loaded, service="checkout-web")) == ["Upstream payments-api timed out"]
    assert messages(search(client, loaded, service="Payments DB")) == ["Pool usage 62%"]
    assert search(client, loaded, service="payments-api").json()["total"] == 5
    assert messages(search(client, loaded, service="unknown")) == []
    assert search(client, loaded, service="bad name!").status_code == 422


def test_filter_by_severity(client, loaded):
    assert search(client, loaded, severity="error").json()["total"] == 3
    assert search(client, loaded, severity=["critical", "warning"]).json()["total"] == 2
    assert messages(search(client, loaded, min_severity="critical")) == ["ALERT high error rate"]
    assert search(client, loaded, min_severity="warning").json()["total"] == 5
    assert search(client, loaded, min_severity="debug").json()["total"] == 8
    assert search(client, loaded, severity="ERR").status_code == 422  # query uses canonical values


def test_filter_by_event_type(client, loaded):
    assert messages(search(client, loaded, event_type=["metric", "config_change"])) == [
        "Pool usage 62%", "Pool size restored to 200"
    ]


def test_filter_by_correlation_id(client, loaded):
    assert messages(search(client, loaded, correlation_id="pay-1")) == [
        "Timeout acquiring DB connection", "Upstream payments-api timed out"
    ]
    assert messages(search(client, loaded, correlation_id="nope")) == []


def test_filter_by_time_range_is_inclusive_and_offset_aware(client, loaded):
    response = search(client, loaded, start="2026-09-14T14:02:05Z", end="2026-09-14T19:34:00+05:30")
    assert messages(response) == [
        "Timeout acquiring DB connection", "Upstream payments-api timed out", "Timeout acquiring DB connection",
        "ALERT high error rate",
    ]
    assert messages(search(client, loaded, start="2026-09-14T14:09:00Z")) == ["Pool size restored to 200"]


def test_time_range_validation(client, loaded):
    assert search(client, loaded, start="2026-09-14T14:02:05").status_code == 422  # naive
    assert search(client, loaded, start="garbage").status_code == 422
    response = search(client, loaded, start="2026-09-14T15:00:00Z", end="2026-09-14T14:00:00Z")
    assert response.status_code == 422
    assert response.json()["detail"] == "start must not be later than end"


def test_text_search_and_combined_filters(client, loaded):
    assert search(client, loaded, q="TIMEOUT").json()["total"] == 2
    assert search(client, loaded, q="62%").json()["total"] == 1
    assert search(client, loaded, q="_").json()["total"] == 0  # wildcard escaped
    combined = search(client, loaded, service="payments-api", min_severity="error", start="2026-09-14T14:02:30Z")
    assert messages(combined) == ["Timeout acquiring DB connection", "ALERT high error rate"]


def test_global_search_across_incidents(client, loaded):
    other = client.post(
        "/api/v1/incidents", json={"title": "other", "severity": "sev3", "detected_at": "2026-09-14T14:00:00Z"}
    ).json()
    post_json(client, other["id"], [make_record(correlation_id="pay-1", message="other incident event")])
    everything = client.get("/api/v1/events", params={"correlation_id": "pay-1"}).json()
    assert everything["total"] == 3
    assert {e["incident_id"] for e in everything["items"]} == {loaded, other["id"]}
    scoped = client.get("/api/v1/events", params={"correlation_id": "pay-1", "incident_id": other["id"]}).json()
    assert [e["message"] for e in scoped["items"]] == ["other incident event"]


def test_unknown_incident_and_event(client):
    assert client.get("/api/v1/incidents/999/events").status_code == 404
    assert client.get("/api/v1/incidents/999/timeline").status_code == 404
    assert client.get("/api/v1/incidents/999/imports").status_code == 404
    assert client.get("/api/v1/events", params={"incident_id": 999}).status_code == 404
    response = client.get("/api/v1/events/999")
    assert response.status_code == 404 and response.json() == {"detail": "event 999 not found"}


def test_get_single_event(client, loaded):
    first = search(client, loaded).json()["items"][0]
    assert client.get(f"/api/v1/events/{first['id']}").json() == first


# --- timeline -------------------------------------------------------------------------


def test_timeline_is_chronological_with_offsets_and_summary(client, loaded, incident):
    timeline = client.get(f"/api/v1/incidents/{loaded}/timeline").json()
    assert timeline["reference"] == incident["reference"]
    assert [e["message"] for e in timeline["entries"]] == CHRONOLOGICAL
    assert timeline["entries"][0]["offset_seconds"] == -660  # 13:55 vs detection at 14:06
    assert timeline["entries"][-1]["offset_seconds"] == 180
    times = [e["occurred_at"] for e in timeline["entries"]]
    assert times == sorted(times)
    assert (timeline["total_events"], timeline["returned_events"], timeline["truncated"]) == (8, 8, False)
    assert timeline["first_event_at"] == "2026-09-14T13:55:00Z"
    assert timeline["last_event_at"] == "2026-09-14T14:09:00Z"
    assert timeline["services"] == ["checkout-web", "payments-api", "payments-db"]
    assert timeline["severity_counts"] == {"debug": 1, "info": 2, "warning": 1, "error": 3, "critical": 1}
    assert timeline["event_type_counts"]["log"] == 4


def test_timeline_ties_break_by_insertion_order(client, incident):
    same_time = [make_record(timestamp="2026-09-14T14:00:00Z", message=f"event {i}") for i in range(5)]
    post_json(client, incident["id"], same_time)
    entries = client.get(f"/api/v1/incidents/{incident['id']}/timeline").json()["entries"]
    assert [e["message"] for e in entries] == [f"event {i}" for i in range(5)]


def test_timeline_merges_multiple_imports(client, incident):
    post_json(client, incident["id"], [make_record(timestamp="2026-09-14T14:05:00Z", message="late file A")])
    post_json(client, incident["id"], [make_record(timestamp="2026-09-14T14:01:00Z", message="early file B")])
    entries = client.get(f"/api/v1/incidents/{incident['id']}/timeline").json()["entries"]
    assert [e["message"] for e in entries] == ["early file B", "late file A"]


def test_timeline_filters_and_limit(client, loaded):
    limited = client.get(f"/api/v1/incidents/{loaded}/timeline", params={"limit": 3}).json()
    assert [e["message"] for e in limited["entries"]] == CHRONOLOGICAL[:3]
    assert (limited["total_events"], limited["returned_events"], limited["truncated"]) == (8, 3, True)
    filtered = client.get(f"/api/v1/incidents/{loaded}/timeline", params={"min_severity": "error"}).json()
    assert filtered["total_events"] == 4
    assert client.get(f"/api/v1/incidents/{loaded}/timeline", params={"limit": 0}).status_code == 422


def test_timeline_for_incident_without_evidence(client, incident):
    timeline = client.get(f"/api/v1/incidents/{incident['id']}/timeline").json()
    assert timeline["entries"] == [] and timeline["total_events"] == 0
    assert timeline["first_event_at"] is None and timeline["services"] == []
