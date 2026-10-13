# Evidence ingestion

Evidence is imported **per incident**, one file per request:

```bash
curl -X POST "http://127.0.0.1:8000/api/v1/incidents/1/imports?filename=events.json" \
     -H "Content-Type: application/json" --data-binary @events.json

curl -X POST "http://127.0.0.1:8000/api/v1/incidents/1/imports?filename=events.csv&timezone=Asia/Kolkata" \
     -H "Content-Type: text/csv" --data-binary @events.csv
```

The file is the raw request body (not multipart). Query parameters:

| Parameter | Required | Meaning |
|---|---|---|
| `filename` | no | Original file name, stored as provenance. Directory parts are stripped. Default `upload.json` / `upload.csv`. |
| `timezone` | no | IANA zone (e.g. `Asia/Kolkata`) applied to timestamps that have **no** UTC offset. Without it such timestamps are rejected. |

## Processing order

1. **Content-Type** must be `application/json`, `text/csv` or `application/csv` → otherwise `415`.
2. **Incident** must exist → otherwise `404` (checked before the body is read).
3. **Size**: body over `IIC_MAX_UPLOAD_BYTES` (default 2 MiB) → `413`. Checked from `Content-Length` and again while streaming.
4. **Decoding**: UTF-8 (a BOM is allowed). Empty or whitespace-only → `422 file is empty`; invalid UTF-8 → `422`.
5. **Parsing**: malformed JSON/CSV → `422` with line/column. More than `IIC_MAX_IMPORT_RECORDS` (default 5000) → `422`. No records → `422 file contains no events`.
6. **Validation and normalisation** of every record. If **any** record is invalid, **nothing is imported** (`422`, with up to 100 errors listing `record`, `field`, `message`, plus `error_count`).
7. **Duplicate detection** (below), then all accepted events and one import record are written in a single transaction → `201` with a summary.

## File formats

**JSON**: either an array of objects, or an object with an `events` array (other top-level keys are ignored). `NaN`/`Infinity` are rejected.

**CSV**: first row is the header (case-insensitive, trimmed; duplicate or empty names rejected). Blank lines are skipped. Every row must have exactly as many cells as the header. An empty cell means "not provided". Quoting follows RFC 4180, so a field containing a comma must be quoted.

## Fields

| Field | Required | Type | Rule |
|---|---|---|---|
| `timestamp` | ✅ | ISO 8601 string, or Unix epoch number | See timestamps below |
| `event_type` | ✅ | string | Normalised via the event-type table |
| `severity` | ✅ | string | Normalised via the severity table |
| `message` | ✅ | string | Trimmed; 1–10 000 characters |
| `service` | | string | Normalised service name; created if new |
| `correlation_id` | | string | ≤ 128 chars; trace/request id linking events |
| `event_id` | | string | ≤ 255 chars; the source system's id (stored as `external_id`) |
| `attributes` | | object (CSV: JSON object text) | Free-form details |

Any **other** field or CSV column is kept in `attributes` under its original name. If the same key also appears inside `attributes`, the record is rejected. Values must have the right JSON type: numbers or booleans are not accepted where a string is required.

## Timestamps → UTC

| Input | Interpretation |
|---|---|
| `2026-09-14T14:02:05Z`, `2026-09-14 19:32:05+05:30` | ISO 8601 with offset, converted to UTC |
| `2026-09-14 19:32:05` (no offset) | Interpreted in the `timezone` parameter; rejected if none given |
| `1789394525` | Unix seconds (UTC) |
| `1789394525000` (≥ 10¹¹) | Unix **milliseconds** |
| `"1789394525"` | Digit-only strings (CSV) are treated as epoch numbers |
| `2026-09-14`, `yesterday`, `true` | Rejected: a time of day is required |

Accepted range: 2000-01-01 to 2099-12-31 UTC. Stored values are UTC. The value exactly as received is kept in `provenance.original_timestamp`.

## Severity normalisation

Case-insensitive; spaces, `-` and `.` are treated as `_`. Unknown values are rejected (no silent guessing).

| Stored | Accepted inputs |
|---|---|
| `debug` | debug, trace, verbose |
| `info` | info, information, informational, notice, ok, low, sev4, p4 |
| `warning` | warning, warn, medium, sev3, p3 |
| `error` | error, err, severe, high, sev2, p2 |
| `critical` | critical, crit, fatal, panic, emergency, emerg, alert, sev1, p1 |

## Event-type normalisation

| Stored | Accepted inputs |
|---|---|
| `log` | log, logs, log_line, app_log, application_log |
| `metric` | metric, metrics, measurement, metric_breach |
| `alert` | alert, alarm, page, monitor, alert_fired |
| `deployment` | deployment, deploy, release, rollout, rollback |
| `config_change` | config_change, config, configuration, configuration_change, feature_flag, flag_change |
| `ticket` | ticket, support_ticket, customer_report, user_report |
| `other` | other, note |

The raw severity and event type are kept in `provenance.original_severity` / `original_event_type`.

## Service names

Trimmed, lower-cased, and runs of spaces/underscores become `-`: `" Payments_API "` → `payments-api`.
The result must match `^[a-z0-9][a-z0-9.-]{0,99}$`. The same rule applies to service filters in queries.

## Duplicate-ingestion policy

Each event gets a SHA-256 **fingerprint**; an incident can hold only one event per fingerprint (enforced by a database unique constraint).

- **With `event_id`**: fingerprint = the `event_id` alone. A re-delivered alert with the same id is a duplicate even if its text changed. **First write wins.**
- **Without `event_id`**: fingerprint = UTC timestamp + service + event type + severity + message (whitespace collapsed) + correlation id, all *after* normalisation. `attributes` are not part of identity. So the same event sent once as `+05:30`/`ERR` JSON and once as `Z`/`error` CSV is still a duplicate.

Duplicates are **skipped, not errors**. Within one file the first occurrence wins (`duplicate_in_file`, with `duplicate_of_record`); an event already stored for the incident is `already_imported` (with `duplicate_of_event_id`). Re-uploading an identical file therefore imports 0 events and returns `identical_file_previously_imported: true`. The import is still recorded, for audit. Fingerprints are per incident: the same event may belong to two incidents.

## Provenance

Each import creates an `evidence_imports` row (file name, format, SHA-256 of the bytes, size, timezone hint, counts). Each event stores `import_id`, `record` (its 1-based position in the file; blank CSV lines are not counted) and the original timestamp/severity/event type. `GET /api/v1/incidents/{id}/imports` lists the uploads.

## Ordering

Files may be in any order. `out_of_order_records` in the summary counts records earlier than one before them in the file. Searches and timelines always sort by `occurred_at`, then by event id (insertion order) for identical timestamps, so results are deterministic.
