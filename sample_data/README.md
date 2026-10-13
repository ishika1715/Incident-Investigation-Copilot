# Sample data

All companies, services, people, identifiers and numbers here are **fictional**.

`python -m app.seed` also runs the investigation engine on each incident.

Each folder is one scenario: `scenario.json` holds the incident (same fields as
`POST /api/v1/incidents`) and lists the evidence files to import with their import options.
Load all four with `python -m app.seed` (run from `backend/`), or import a file by hand; see
[`docs/ingestion.md`](../docs/ingestion.md).

| Scenario | File | Records | What it shows |
|---|---|---|---|
| `payment_timeouts` | `events.json` | 19 (18 imported, 1 duplicate) | Config change shrinks the DB pool → payments-api timeouts → checkout failures. Mixed `Z` / `+05:30` / epoch-millisecond timestamps, records out of order, severity aliases (`WARN`, `err`, `P1`, `notice`, `ok`), a re-delivered alert skipped as a duplicate by its `event_id`, and correlation ids linking checkout-web and payments-api. |
| `deployment_errors` | `events.csv` | 15 | 5xx rate rises after a release and recovers after rollback. CSV with timestamps **without an offset** in local time (imported with `timezone=Asia/Kolkata`), `deploy`/`rollback` aliases, and extra columns (`version`, `error_rate_pct`, `region`) kept as attributes. A healthy service (`inventory-service`) is included for contrast. |
| `conflicting_signals` | `events.json` | 17 | A deployment, dependency timeouts and client retries all appear. Errors started **before** the deployment and **continued after its rollback**; the "slow" dependency reports itself **healthy**; recovery follows a retry-limit flag change. Exercises contradicting evidence: retry amplification should rank first and the other two hypotheses should be penalised. |
| `insufficient_evidence` | `events.json` | 3 | Two vague user reports (no service) and one normal metric. No errors, alerts or correlation ids: a later analysis stage should report that the evidence cannot support a conclusion. |
