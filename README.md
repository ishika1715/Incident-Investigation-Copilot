# Enterprise Incident Investigation Copilot

A locally runnable tool that helps engineers investigate production incidents: collect evidence,
build a timeline, track root-cause hypotheses, and write investigation reports. The analysis is
deterministic and rule-based; the application uses **no AI services, LLMs, or embeddings**.

**Stack:** Python 3.12 · FastAPI · Pydantic v2 · SQLAlchemy 2 · SQLite · pytest + HTTPX
(the React + Vite frontend arrives in a later stage).

## Status

| Stage | Scope | State |
|---|---|---|
| 1 | Backend foundation: config, database, models, schemas, health endpoint, tests | ✅ Done |
| 2 | Incidents API, JSON/CSV evidence import, normalisation, de-duplication, search, timeline, sample data | ✅ Done |
| 3 | Deterministic investigation engine: correlation, hypothesis rules and scoring, evidence links, reports | ✅ Done |
| 4+ | Frontend, packaging | Not started |

## Prerequisites

- Python **3.12** (the current project environment uses Python 3.12.3; clean-install and cross-version reproducibility have not been verified)
- macOS/Linux shell (Windows: use `.venv\Scripts\activate` instead of `source`)

No database server is needed. SQLite is part of Python.

## Backend setup

From the repository root:

```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env          # optional; every setting has a safe default
```

`requirements.txt` holds the runtime dependencies; `requirements-dev.txt` adds pytest and HTTPX.

## Run

```bash
cd backend
source .venv/bin/activate
uvicorn app.main:app --reload
```

Equivalent: `python -m app`, which uses `IIC_HOST` and `IIC_PORT`.

- Health check: <http://127.0.0.1:8000/api/v1/health>
- Interactive API docs: <http://127.0.0.1:8000/docs>

The SQLite database (`backend/data/incident_copilot.db` by default) and its tables are created
automatically at startup. To create them without starting the server:

```bash
python -m app.db_init
```

Load the four fictional sample incidents (and run the investigation engine on each) ([`sample_data/`](sample_data/README.md)):

```bash
python -m app.seed            # refuses if incidents already exist
python -m app.seed --reset    # DESTRUCTIVE: drop all tables and reseed
```

**Data-loss warning:** `python -m app.seed --reset` drops every application table before reseeding
and destroys existing local incidents, evidence, analyses, and reports. It is not a harmless
upgrade command. Deleting `backend/data/` also permanently removes the local SQLite database.

The application does not automatically migrate incompatible legacy database constraints. In
particular, a database whose `analysis_runs.outcome` CHECK constraint does not allow
`inconclusive` fails fast at startup with an actionable compatibility error; the application
does not rewrite that database. Keep a backup before any deliberate data replacement. A fresh
database can be selected through `IIC_DATABASE_URL`; moving existing data requires a separately
planned migration or export/import procedure.

## Test

```bash
cd backend
source .venv/bin/activate
pytest
```

Tests use a fresh temporary SQLite file each time, ignore `backend/.env`, and treat any warning as
an error. If the execution environment's default temporary directory is not writable, run the
command as `TMPDIR=/tmp pytest`; this is an environment-specific workaround, not a universal
requirement.

## Configuration

Settings are read from environment variables prefixed `IIC_`, then from `backend/.env`
(see [`backend/.env.example`](backend/.env.example)).

| Variable | Default | Notes |
|---|---|---|
| `IIC_APP_NAME` | Enterprise Incident Investigation Copilot | Shown in health response and API docs |
| `IIC_ENVIRONMENT` | `development` | `development` \| `test` \| `production` |
| `IIC_DEBUG` | `false` | FastAPI debug mode |
| `IIC_LOG_LEVEL` | `INFO` | Standard logging levels |
| `IIC_DATABASE_URL` | `sqlite:///./data/incident_copilot.db` | SQLite only; relative paths resolve against `backend/` |
| `IIC_DATABASE_ECHO` | `false` | Log SQL statements |
| `IIC_MAX_UPLOAD_BYTES` | `2097152` | Max evidence file size (bytes); larger → `413` |
| `IIC_MAX_IMPORT_RECORDS` | `5000` | Max records per evidence file |
| `IIC_HOST` / `IIC_PORT` | `127.0.0.1` / `8000` | Used by `python -m app` |

## API

Full reference: [docs/api.md](docs/api.md). Import format and normalisation rules:
[docs/ingestion.md](docs/ingestion.md).

| Method | Path | Description |
|---|---|---|
| GET | `/api/v1/health` | `200 ok` when the database answers, `503 degraded` otherwise |
| POST / GET | `/api/v1/incidents` | Create; list with filters + pagination |
| GET | `/api/v1/incidents/{id}` | One incident (includes `evidence_count`) |
| POST / GET | `/api/v1/incidents/{id}/imports` | Import a JSON/CSV evidence file; list uploads |
| GET | `/api/v1/incidents/{id}/events` | Search an incident's evidence |
| GET | `/api/v1/incidents/{id}/timeline` | Chronological timeline with offsets and counts |
| GET | `/api/v1/events`, `/api/v1/events/{id}` | Cross-incident evidence search; one event |
| GET | `/api/v1/services` | Known services |
| POST / GET | `/api/v1/incidents/{id}/analysis` | Run the investigation engine; latest run |
| GET | `/api/v1/incidents/{id}/hypotheses` | Ranked hypotheses with scores and evidence links |
| GET | `/api/v1/incidents/{id}/reports[/{v}[/markdown]]` | Report versions, JSON or Markdown |

How the engine decides: [docs/investigation-engine.md](docs/investigation-engine.md).

Quick try after `python -m app.seed`:

```bash
curl -s "http://127.0.0.1:8000/api/v1/incidents/4/timeline?min_severity=error"
curl -s "http://127.0.0.1:8000/api/v1/incidents/4/reports/1/markdown"
```

## Data model

| Table | Purpose | Key rules |
|---|---|---|
| `services` | Systems that incidents and evidence belong to | Unique `name`; `tier` 1–4 |
| `incidents` | An investigation | Unique `reference`; severity/status enums; `mitigated_at`/`resolved_at` ≥ `detected_at`; primary service `ON DELETE SET NULL` |
| `evidence_imports` | One row per uploaded file (provenance) | Name, format, SHA-256, size, timezone hint; `imported + duplicates = total` |
| `evidence_events` | Timestamped logs, alerts, deploys, metrics… | `ON DELETE CASCADE` from incident; unique `(incident_id, fingerprint)` enforces the duplicate policy; correlation id, external id, original raw values, `import_id` + record number |
| `hypotheses` | Candidate root causes (engine: rule, rank, score 0–100, factor breakdown) | `confidence` 0–1; title unique per incident |
| `hypothesis_evidence` | Links evidence to hypotheses (supports / contradicts / neutral) | Composite foreign keys through `incident_id` stop links between different incidents; one link per pair; `weight` 0–1 |
| `analysis_runs` | One engine execution: version, evidence digest, outcome, full result, result digest | Unique `(incident_id, engine_version, evidence_digest)` makes repeat analysis idempotent |
| `investigation_reports` | Versioned write-ups (engine drafts: Markdown + structured JSON) | Unique `(incident_id, version)`; `finalized_at` set only when `status = final`; `root_cause` is never set by the engine |

All tables have integer primary keys, `created_at`/`updated_at` timestamps, named constraints, and
indexes on their main lookup paths. Datetimes are stored in UTC and returned timezone-aware; naive
datetimes are rejected. SQLite foreign-key enforcement (`PRAGMA foreign_keys=ON`) is enabled on
every connection.

## Project layout

```
backend/
├── app/
│   ├── main.py          # create_app() factory + ASGI `app`
│   ├── __main__.py      # `python -m app`
│   ├── config.py        # Settings (env vars / .env)
│   ├── database.py      # engine, sessions, init_db, get_db dependency
│   ├── db_init.py       # `python -m app.db_init`
│   ├── seed.py          # `python -m app.seed [--reset]`
│   ├── errors.py        # error types + safe JSON error handlers
│   ├── api/v1/          # routers: health, incidents, events, services
│   ├── models/          # SQLAlchemy models + enums
│   ├── schemas/         # Pydantic request/response schemas
│   ├── engine/          # deterministic investigation engine (pure Python, no DB)
│   └── services/        # business logic: ingestion, normalisation, search/timeline, analysis
├── tests/
├── requirements.txt
├── requirements-dev.txt
├── pyproject.toml       # pytest configuration
└── .env.example
docs/                    # api.md, ingestion.md, investigation-engine.md
sample_data/             # four fictional incident scenarios
```
