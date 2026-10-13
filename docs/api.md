# API reference (v1)

Base URL `http://127.0.0.1:8000/api/v1`. Interactive docs: `/docs`. All timestamps are ISO 8601; responses are UTC (`Z`). Query datetimes **must** include an offset.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness + database check (`200` / `503`) |
| POST | `/incidents` | Create an incident (`201`) |
| GET | `/incidents` | List/filter incidents (paginated, newest `detected_at` first) |
| GET | `/incidents/{id}` | One incident |
| POST | `/incidents/{id}/imports` | Import a JSON/CSV evidence file (see [ingestion.md](ingestion.md)) |
| GET | `/incidents/{id}/imports` | Upload history (provenance) |
| GET | `/incidents/{id}/events` | Search the incident's events (paginated) |
| GET | `/incidents/{id}/timeline` | Chronological timeline with summary |
| GET | `/events` | Search events across incidents (optional `incident_id`) |
| GET | `/events/{id}` | One event |
| GET | `/services` | Known services (created automatically from incidents and evidence) |
| POST | `/incidents/{id}/analysis` | Run the investigation engine (`201` new run, `200` reused) |
| GET | `/incidents/{id}/analysis` | Latest analysis run |
| GET | `/incidents/{id}/hypotheses` | Ranked hypotheses with evidence links |
| GET | `/incidents/{id}/reports`, `/reports/{v}`, `/reports/{v}/markdown` | Investigation reports |

Engine rules, scoring and report format: [investigation-engine.md](investigation-engine.md).

### Create incident

```json
POST /incidents
{
  "title": "Checkout payments timing out",
  "severity": "sev1",
  "status": "open",
  "primary_service": "payments-api",
  "detected_at": "2026-09-14T14:06:00Z",
  "summary": "optional", "mitigated_at": null, "resolved_at": null
}
```

`severity`: `sev1`–`sev4`. `status`: `open`, `investigating`, `mitigated`, `resolved`, `closed`. The server assigns `reference` (`INC-0001`, …); sending it, or any other unknown field, is a `422`. `mitigated_at`/`resolved_at` must not be before `detected_at`.

### Incident filters (`GET /incidents`)

`status` (repeatable), `severity` (repeatable), `service` (primary service name), `q` (case-insensitive text in title/summary, or exact reference), `detected_from`, `detected_to` (inclusive).

### Event filters (`/incidents/{id}/events`, `/events`, `/incidents/{id}/timeline`)

| Parameter | Meaning |
|---|---|
| `service` | service name (normalised like on import) |
| `severity` | exact level(s), repeatable: `debug`, `info`, `warning`, `error`, `critical` |
| `min_severity` | this level or higher |
| `event_type` | repeatable: `log`, `metric`, `alert`, `deployment`, `config_change`, `ticket`, `other` |
| `correlation_id` | exact match |
| `start`, `end` | inclusive time range |
| `q` | case-insensitive text in the message |
| `order` | `asc` (default) or `desc`, by `occurred_at` then id (not on timeline) |

Timeline also takes `limit` (1–5000, default 1000) and reports `truncated`. Each entry has `offset_seconds` relative to the incident's `detected_at` (negative = before detection).

### Pagination

`page` (≥ 1, default 1) and `page_size` (1–100, default 50). Responses: `{"items": [...], "total", "page", "page_size", "pages"}`. A page past the end returns an empty `items`.

## Errors

No response includes stack traces, exception text or server paths.

| Status | When | Body |
|---|---|---|
| 404 | Unknown incident/event | `{"detail": "incident 7 not found"}` |
| 413 | Upload over size limit | `{"detail": "file exceeds the 2097152-byte upload limit"}` |
| 415 | Wrong upload Content-Type | `{"detail": "unsupported Content-Type 'text/plain'; …"}` |
| 422 | Invalid query/body | `{"detail": "Request validation failed", "errors": [{"location": "query.page", "message": "…"}]}` |
| 422 | Invalid import file | `{"detail": "2 of 40 records failed validation; nothing was imported", "error_count": 2, "errors": [{"record": 7, "field": "timestamp", "message": "…"}]}` |
| 500 | Unexpected failure | `{"detail": "Internal server error"}` (details only in the server log) |
