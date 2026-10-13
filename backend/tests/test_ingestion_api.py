import json

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import make_record, post_csv, post_json

CSV_HEADER = "timestamp,service,event_type,severity,message,correlation_id,event_id"


def events_of(client, incident_id):
    return client.get(f"/api/v1/incidents/{incident_id}/events", params={"page_size": 100}).json()


# --- happy paths ---------------------------------------------------------------


def test_json_import_persists_normalised_events_with_provenance(client, incident):
    records = [
        make_record(severity="WARN", event_type="Log", service="Payments_API", correlation_id="pay-1",
                    timestamp="2026-09-14T19:32:05+05:30", attributes={"pool": 50}, region="ap-south-1"),
        make_record(timestamp=1789394580000, event_type="alarm", severity="P1", event_id="ALRT-1"),
    ]
    response = post_json(client, incident["id"], records, filename="/home/alice/exports/payments.json")
    assert response.status_code == 201, response.text
    summary = response.json()
    imp = summary["evidence_import"]
    assert (imp["total_records"], imp["imported_count"], imp["duplicate_count"]) == (2, 2, 0)
    assert imp["filename"] == "payments.json"  # directories stripped
    assert imp["file_format"] == "json"
    assert len(imp["content_sha256"]) == 64
    assert summary["earliest_event_at"] == "2026-09-14T14:02:05Z"
    assert summary["latest_event_at"] == "2026-09-14T14:03:00Z"

    first, second = events_of(client, incident["id"])["items"]
    assert first["occurred_at"] == "2026-09-14T14:02:05Z"
    assert (first["level"], first["source_type"], first["service_name"]) == ("warning", "log", "payments-api")
    assert first["correlation_id"] == "pay-1"
    assert first["attributes"] == {"pool": 50, "region": "ap-south-1"}  # unknown fields kept
    assert first["provenance"] == {
        "import_id": imp["id"],
        "filename": "payments.json",
        "record": 1,
        "original_timestamp": "2026-09-14T19:32:05+05:30",
        "original_severity": "WARN",
        "original_event_type": "Log",
    }
    assert (second["level"], second["source_type"], second["external_id"]) == ("critical", "alert", "ALRT-1")
    assert second["provenance"]["original_timestamp"] == "1789394580000"
    assert client.get(f"/api/v1/incidents/{incident['id']}").json()["evidence_count"] == 2


def test_json_object_with_events_key_is_accepted(client, incident):
    response = post_json(client, incident["id"], {"events": [make_record()], "exported_by": "tool"})
    assert response.status_code == 201


def test_csv_import_with_extra_columns_and_timezone_hint(client, incident):
    csv_text = (
        "Timestamp,Service,Event_Type,Severity,Message,version,attributes\n"
        '2026-09-14 19:32:05,orders-service,deploy,info,"Deploy v2, canary",2.14.0,"{""canary"": 10}"\n'
        "\n"
        "2026-09-14 19:33:00,orders-service,log,ERR,NullPointerException,2.14.0,\n"
    )
    response = post_csv(client, incident["id"], csv_text, timezone="Asia/Kolkata", filename="deploy.csv")
    assert response.status_code == 201, response.text
    assert response.json()["evidence_import"]["timezone_hint"] == "Asia/Kolkata"
    first, second = events_of(client, incident["id"])["items"]
    assert first["occurred_at"] == "2026-09-14T14:02:05Z"
    assert first["message"] == "Deploy v2, canary"
    assert first["source_type"] == "deployment"
    assert first["attributes"] == {"canary": 10, "version": "2.14.0"}
    assert second["attributes"] == {"version": "2.14.0"}
    assert second["provenance"]["record"] == 2  # blank line is not a record


def test_csv_with_utf8_bom_and_crlf(client, incident):
    text = "﻿timestamp,event_type,severity,message\r\n2026-09-14T14:02:05Z,log,info,hello\r\n"
    assert post_csv(client, incident["id"], text.encode("utf-8")).status_code == 201


def test_content_type_parameters_are_ignored(client, incident):
    response = client.post(
        f"/api/v1/incidents/{incident['id']}/imports",
        content=json.dumps([make_record()]),
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    assert response.status_code == 201


# --- file-level rejections -------------------------------------------------------


def assert_rejected(response, status: int, fragment: str):
    assert response.status_code == status, response.text
    body = response.json()
    assert fragment in body["detail"], body
    assert "Traceback" not in response.text and "/Users/" not in response.text and "site-packages" not in response.text
    return body


@pytest.mark.parametrize("payload", [b"", b"   \n\t "])
def test_empty_files_rejected(client, incident, payload):
    assert_rejected(post_json(client, incident["id"], payload), 422, "file is empty")
    assert_rejected(post_csv(client, incident["id"], payload), 422, "file is empty")


def test_files_without_events_rejected(client, incident):
    assert_rejected(post_json(client, incident["id"], []), 422, "no events")
    assert_rejected(post_json(client, incident["id"], {"events": []}), 422, "no events")
    assert_rejected(post_csv(client, incident["id"], CSV_HEADER + "\n"), 422, "no events")
    assert_rejected(post_csv(client, incident["id"], CSV_HEADER + "\n\n,,,,,,\n"), 422, "no events")


@pytest.mark.parametrize(
    "payload, fragment",
    [
        (b'[{"timestamp": "2026-09-14T14:02:05Z",', "malformed JSON"),
        (b"{'single': 'quotes'}", "malformed JSON"),
        (b'[{"timestamp": NaN}]', "NaN is not allowed"),
        (b'"just a string"', "must be an array"),
        (b'{"records": []}', "must be an array"),
        (b"42", "must be an array"),
    ],
)
def test_malformed_json_rejected(client, incident, payload, fragment):
    assert_rejected(post_json(client, incident["id"], payload), 422, fragment)


def test_malformed_json_reports_position(client, incident):
    body = assert_rejected(post_json(client, incident["id"], b'[\n  {"a": 1,}\n]'), 422, "line 2")
    assert body["errors"] == [{"message": body["detail"], "record": None, "field": None}]


@pytest.mark.parametrize(
    "text, fragment",
    [
        ('timestamp,event_type,severity,message\n2026-09-14T14:02:05Z,log,info,"unterminated\n', "malformed CSV"),
        ('timestamp,event_type,severity,message\n2026-09-14T14:02:05Z,log,info,"quoted"trailing\n', "malformed CSV"),
        ("timestamp,event_type,message\n2026-09-14T14:02:05Z,log,hi\n", "missing required column(s): severity"),
        ("timestamp,event_type,severity,message,Message\nx,y,z,a,b\n", "repeats column(s): message"),
        ("timestamp,,severity,message\nx,y,z,a\n", "empty column name"),
    ],
)
def test_malformed_csv_rejected(client, incident, text, fragment):
    assert_rejected(post_csv(client, incident["id"], text), 422, fragment)


def test_csv_row_with_wrong_field_count_is_a_record_error(client, incident):
    text = "timestamp,event_type,severity,message\n2026-09-14T14:02:05Z,log,info,ok\n2026-09-14T14:02:06Z,log,info,a,extra\n"
    body = assert_rejected(post_csv(client, incident["id"], text), 422, "1 of 2 records failed")
    assert body["errors"][0]["record"] == 2
    assert "5 fields but the header has 4" in body["errors"][0]["message"]


def test_invalid_utf8_rejected(client, incident):
    assert_rejected(post_csv(client, incident["id"], b"timestamp,message\n\xff\xfe\x00bad"), 422, "not valid UTF-8")


@pytest.mark.parametrize("content_type", ["text/plain", "application/xml", "multipart/form-data; boundary=x", None])
def test_unsupported_content_type(client, incident, content_type):
    headers = {"Content-Type": content_type} if content_type else {}
    response = client.post(f"/api/v1/incidents/{incident['id']}/imports", content=b"[]", headers=headers)
    assert_rejected(response, 415, "unsupported Content-Type")


def test_unknown_incident_rejected_before_body_is_processed(client):
    assert_rejected(post_json(client, 999, [make_record()]), 404, "incident 999 not found")
    assert_rejected(post_csv(client, 999, b"not even csv"), 404, "incident 999 not found")


def test_invalid_timezone_parameter(client, incident):
    assert_rejected(post_json(client, incident["id"], [make_record()], timezone="Mars/Base"), 422, "unknown timezone")


# --- limits ----------------------------------------------------------------------


@pytest.fixture
def small_client(settings):
    app = create_app(settings.model_copy(update={"max_upload_bytes": 600, "max_import_records": 3}))
    with TestClient(app) as test_client:
        incident = test_client.post(
            "/api/v1/incidents", json={"title": "t", "severity": "sev3", "detected_at": "2026-09-14T14:06:00Z"}
        ).json()
        yield test_client, incident["id"]


def test_oversized_upload_rejected_by_content_length(small_client):
    client, incident_id = small_client
    body = assert_rejected(post_json(client, incident_id, b"[" + b" " * 700 + b"]"), 413, "600-byte upload limit")
    assert "errors" not in body


def test_oversized_upload_rejected_while_streaming(small_client):
    client, incident_id = small_client

    def chunks():  # no Content-Length header: chunked transfer
        yield b"["
        for _ in range(20):
            yield b" " * 50
        yield b"]"

    response = client.post(
        f"/api/v1/incidents/{incident_id}/imports", content=chunks(), headers={"Content-Type": "application/json"}
    )
    assert_rejected(response, 413, "upload limit")


def test_upload_at_exact_limit_is_accepted(small_client):
    client, incident_id = small_client
    content = json.dumps([make_record()]).encode()
    content = content[:-1] + b" " * (600 - len(content)) + b"]"
    assert len(content) == 600
    assert post_json(client, incident_id, content).status_code == 201


def test_too_many_records_rejected(small_client):
    client, incident_id = small_client
    records = [{"timestamp": f"2026-09-14T14:0{i}:00Z", "event_type": "log", "severity": "info", "message": "m"}
               for i in range(4)]
    assert_rejected(post_json(client, incident_id, records), 422, "file has 4 records; the limit is 3")
    csv_text = "timestamp,event_type,severity,message\n" + "".join(
        f"2026-09-14T14:0{i}:00Z,log,info,m\n" for i in range(4)
    )
    assert_rejected(post_csv(client, incident_id, csv_text), 422, "more than 3 records")


# --- record-level validation -------------------------------------------------------


def record_errors(response):
    assert response.status_code == 422, response.text
    return {(e["record"], e["field"]): e["message"] for e in response.json()["errors"]}


def test_missing_required_fields(client, incident):
    records = [
        make_record(timestamp=None),
        make_record(message="   "),
        {"service": "x"},
    ]
    errors = record_errors(post_json(client, incident["id"], records))
    assert errors[(1, "timestamp")] == "field is required"
    assert errors[(2, "message")] == "field is required"
    assert {(3, f) for f in ("timestamp", "event_type", "severity", "message")} <= errors.keys()


def test_missing_values_in_csv_cells(client, incident):
    text = CSV_HEADER + "\n,payments-api,log,error,boom,,\n2026-09-14T14:02:05Z,payments-api,,error,boom,,\n"
    errors = record_errors(post_csv(client, incident["id"], text))
    assert errors.keys() == {(1, "timestamp"), (2, "event_type")}


@pytest.mark.parametrize(
    "timestamp, fragment",
    [
        ("not-a-date", "must include a time"),
        ("2026-02-30T10:00:00Z", "not valid ISO 8601"),
        ("2026-09-14T14:02:05", "no UTC offset"),
        ("1990-01-01T00:00:00Z", "outside the supported range"),
        (True, "ISO 8601 string or a Unix epoch"),
        ([2026, 9, 14], "ISO 8601 string or a Unix epoch"),
    ],
)
def test_invalid_timestamps(client, incident, timestamp, fragment):
    errors = record_errors(post_json(client, incident["id"], [make_record(timestamp=timestamp)]))
    assert fragment in errors[(1, "timestamp")]


def test_wrong_field_types(client, incident):
    records = [
        make_record(message=123),
        make_record(severity=3),
        make_record(correlation_id=42),
        make_record(attributes=["not", "an", "object"]),
        make_record(service="bad service!"),
        make_record(event_type="tweet", severity="urgent"),
        "not an object",
        make_record(event_id="x" * 256),
        make_record(attributes={"version": "1"}, version="2"),
    ]
    errors = record_errors(post_json(client, incident["id"], records))
    assert errors[(1, "message")] == "must be a string"
    assert errors[(2, "severity")] == "must be a string"
    assert errors[(3, "correlation_id")] == "must be a string"
    assert errors[(4, "attributes")] == "must be an object"
    assert "invalid service name" in errors[(5, "service")]
    assert "unknown event type 'tweet'" in errors[(6, "event_type")]
    assert "unknown severity 'urgent'" in errors[(6, "severity")]
    assert errors[(7, None)] == "record must be an object"
    assert "at most 255" in errors[(8, "event_id")]
    assert "appears both" in errors[(9, "version")]


def test_invalid_csv_attributes_cell(client, incident):
    text = "timestamp,event_type,severity,message,attributes\n2026-09-14T14:02:05Z,log,info,m,{not json}\n"
    assert record_errors(post_csv(client, incident["id"], text)) == {(1, "attributes"): "must be a JSON object"}


def test_import_is_atomic(client, incident):
    response = post_json(client, incident["id"], [make_record(), make_record(severity="nope"), make_record()])
    body = response.json()
    assert response.status_code == 422
    assert body["detail"] == "1 of 3 records failed validation; nothing was imported"
    assert body["error_count"] == 1
    assert events_of(client, incident["id"])["total"] == 0
    assert client.get(f"/api/v1/incidents/{incident['id']}/imports").json() == []
    assert client.get("/api/v1/services").json() == [
        s for s in client.get("/api/v1/services").json() if s["name"] == "payments-api"
    ]


def test_error_list_is_capped(client, incident):
    records = [make_record(severity="nope") for _ in range(150)]
    body = post_json(client, incident["id"], records).json()
    assert body["error_count"] == 150
    assert len(body["errors"]) == 100


# --- duplicates --------------------------------------------------------------------


def test_duplicates_within_file_are_skipped_first_wins(client, incident):
    records = [
        make_record(message="Timeout   acquiring DB connection after 5000 ms"),  # same after whitespace collapse
        make_record(),
        make_record(event_id="ALRT-1", message="first delivery"),
        make_record(event_id="ALRT-1", message="re-delivered with different text"),
        make_record(correlation_id="other"),  # differs -> not a duplicate
    ]
    summary = post_json(client, incident["id"], records).json()
    assert summary["evidence_import"]["imported_count"] == 3
    assert summary["evidence_import"]["duplicate_count"] == 2
    assert summary["duplicates"] == [
        {"record": 2, "reason": "duplicate_in_file", "duplicate_of_record": 1, "duplicate_of_event_id": None},
        {"record": 4, "reason": "duplicate_in_file", "duplicate_of_record": 3, "duplicate_of_event_id": None},
    ]
    messages = [e["message"] for e in events_of(client, incident["id"])["items"]]
    assert "first delivery" in messages and "re-delivered with different text" not in messages


def test_reimporting_same_file_imports_nothing(client, incident):
    records = [make_record(), make_record(event_id="ALRT-1")]
    first = post_json(client, incident["id"], records).json()
    assert first["identical_file_previously_imported"] is False
    second = post_json(client, incident["id"], records).json()
    assert second["identical_file_previously_imported"] is True
    assert second["evidence_import"]["imported_count"] == 0
    assert second["evidence_import"]["duplicate_count"] == 2
    assert {d["reason"] for d in second["duplicates"]} == {"already_imported"}
    assert all(d["duplicate_of_event_id"] for d in second["duplicates"])
    assert events_of(client, incident["id"])["total"] == 2
    assert len(client.get(f"/api/v1/incidents/{incident['id']}/imports").json()) == 2


def test_same_event_in_different_format_is_a_duplicate(client, incident):
    post_json(client, incident["id"], [make_record(timestamp="2026-09-14T19:32:05+05:30", severity="ERR")])
    text = CSV_HEADER + "\n2026-09-14T14:02:05Z,payments-api,log,error,Timeout acquiring DB connection after 5000 ms,,\n"
    summary = post_csv(client, incident["id"], text).json()
    assert summary["evidence_import"]["duplicate_count"] == 1


def test_duplicates_are_scoped_to_one_incident(client, incident):
    other = client.post(
        "/api/v1/incidents", json={"title": "other", "severity": "sev4", "detected_at": "2026-09-14T14:00:00Z"}
    ).json()
    assert post_json(client, incident["id"], [make_record()]).json()["evidence_import"]["imported_count"] == 1
    assert post_json(client, other["id"], [make_record()]).json()["evidence_import"]["imported_count"] == 1


# --- ordering ----------------------------------------------------------------------


def test_out_of_order_records_are_counted_and_stored_in_time_order(client, incident):
    records = [
        make_record(timestamp="2026-09-14T14:05:00Z", message="third"),
        make_record(timestamp="2026-09-14T14:01:00Z", message="first"),
        make_record(timestamp="2026-09-14T14:03:00Z", message="second"),
        make_record(timestamp="2026-09-14T14:06:00Z", message="fourth"),
    ]
    summary = post_json(client, incident["id"], records).json()
    assert summary["out_of_order_records"] == 2
    assert summary["earliest_event_at"] == "2026-09-14T14:01:00Z"
    items = events_of(client, incident["id"])["items"]
    assert [e["message"] for e in items] == ["first", "second", "third", "fourth"]
    assert [e["provenance"]["record"] for e in items] == [2, 3, 1, 4]
