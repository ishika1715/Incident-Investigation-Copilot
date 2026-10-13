# Investigation engine (v1.0.0)

A deterministic, rule-based engine in `backend/app/engine/`. It uses **no LLM, AI service,
embeddings, randomness, network access or wall-clock time**. Given the same evidence and the same
`ENGINE_VERSION`, it produces byte-identical output.

```
signals.py      classify events with documented keyword patterns
correlation.py  group events: trace ids, service+type bursts, change windows; infer call edges
observations.py restate evidence as facts (no inference)
rules.py        generate hypothesis candidates with explicit scoring factors
scoring.py      score, cap, classify and rank candidates
linking.py      turn factors into per-event supports/contradicts references
report.py       structured report + Markdown
engine.py       orchestration, insufficient-evidence decision, digests
```

## API

| Method | Path | |
|---|---|---|
| POST | `/api/v1/incidents/{id}/analysis` | Run the engine. `201` with a new run and a new draft report version, or `200` with `reused: true` when evidence and engine version are unchanged |
| GET | `/api/v1/incidents/{id}/analysis` | Latest run (full structured result) |
| GET | `/api/v1/incidents/{id}/hypotheses` | Current hypotheses, ranked, with evidence links and score breakdown |
| GET | `/api/v1/incidents/{id}/reports` | Report versions |
| GET | `/api/v1/incidents/{id}/reports/{version}` | One report (structured JSON + Markdown) |
| GET | `/api/v1/incidents/{id}/reports/{version}/markdown` | Markdown only (`text/markdown`) |

## Observations vs hypotheses

* **Observations** (`obs-001`, …) only restate evidence: counts per service, changes, alerts,
  timeouts, retries, healthy signals, user reports and traces. Every observation lists its event ids.
* **Hypotheses** are inferences produced by rules. Each has a score, status, factor-by-factor
  explanation, and supporting/contradicting event ids.
* The engine never sets status `confirmed` and never fills the report's `root_cause`: only a person
  can confirm a cause.

## Signals (case-insensitive)

| Signal | Definition |
|---|---|
| problem | `log`/`metric`/`alert`/`other` at `warning` or above (tickets and changes excluded) |
| error | as above at `error` or above |
| onset | the first problem event |
| change | `deployment` or `config_change` |
| rollback | change whose original type is `rollback`, or message matches `roll back`/`rolled back`/`rollback`/`revert` |
| timeout | problem event matching `timeout`, `time out`, `timed out`, `deadline exceeded`, `pool exhausted`, `connection acquisition took` |
| database wording | `db`, `database`, `sql`, `postgres`, `mysql`, `connection pool`, `pool exhausted` |
| retry | telemetry matching `retry/retries/retrying/retried`, `backoff`, `attempt N/M` |
| retry-setting change | change whose message contains `retry`/`retries` |
| recovery | info-or-lower metric, or info-or-lower log/alert saying resolved/recovered/restored/healthy/normal/baseline |
| healthy | info-or-lower telemetry saying `healthy` or `normal` |
| degradation | `metric` or `alert` at `warning` or above |
| load increase | problem event mentioning request rate / rps / qps / requests per second / traffic |
| service mention | a known service name appears in the message as a whole word |

## Correlation

| Group | Rule | Basis |
|---|---|---|
| `trace:<id>` | ≥ 2 events share a `correlation_id` | explicit id |
| `burst:<service>:<type>:<n>` | ≥ 2 problem events of one service and event type, gaps ≤ 5 min | service identity + event type + bounded proximity (caveat attached) |
| `change:<event>` | problem events on a changed service ≤ 30 min after a non-rollback change | temporal (caveat: not causation) |

**Call edges** (`caller → callee`): a problem message naming another service
(`message_mention`), or, inside one trace, every other failing service calls the service that
failed first (`trace_order`, assumes the callee logs its failure first). Mentions win over ordering.

## Rules and factors

Factor *basis* is one of `temporal`, `service_identity` (both **correlational**), or
`explicit_link`, `direct_observation`, `intervention` (**corroborating**).

### `deployment_regression`: a deployment or config change introduced the failure

Candidates: non-rollback changes with a service, from 2 h before to the moment of detection.
Changes after detection are treated as remediation. Changes to the same service with the same
`version` attribute and ≤ 30 min apart form one candidate (e.g. canary + promotion).

| Factor | Points | Basis | Condition |
|---|---:|---|---|
| `errors_increase_after_change` | +20 | service_identity | more errors on the service in the 30 min after than in the 30 min before |
| `onset_follows_change` | +10 | temporal | the incident's first problem event is ≤ 15 min after the change |
| `errors_tagged_with_new_version` | +20 | explicit_link | error events carry `attributes.version` equal to the deployed version |
| `caller_failures_traced_to_service` | +15 | explicit_link | callers' failures share trace ids with the service's events after the change |
| `recovery_after_rollback` | +25 | intervention | after the last rollback/revert, recovery signals and no errors within 30 min |
| `errors_before_change` | −20 | direct_observation | errors on the service in the 30 min before the change |
| `errors_persist_after_rollback` | −25 | direct_observation | errors within 30 min after the last rollback/revert |
| `no_errors_on_changed_service` | −15 | direct_observation | no errors on the service within 30 min after the change |

### `dependency_timeout`: a database or dependency was slow or unavailable

Each timeout is attributed to the services its message names. Failing that, database wording maps
it to known database services (`*-db`, `*-database`, …), preferring the caller's family
(`payments-api` → `payments-db`), or to a virtual "`<caller> database`". Timeouts that name no
dependency create no hypothesis. The window is the first to last attributed timeout, ± 5 min.

| Factor | Points | Basis | Condition |
|---|---:|---|---|
| `timeouts_name_dependency` | +20 | explicit_link | ≥ 1 timeout attributed to the dependency |
| `repeated_timeouts` | +10 | explicit_link | ≥ 3 such timeouts |
| `multiple_callers_affected` | +10 | direct_observation | ≥ 2 distinct callers |
| `dependency_reports_degradation` | +20 | direct_observation | the dependency's own warning+ metric/alert in the window |
| `circuit_breaker_opened` | +10 | explicit_link | "circuit breaker open" naming it (or database wording for databases) |
| `user_requests_fail_on_dependency` | +15 | explicit_link | a trace spanning ≥ 2 services includes an attributed timeout |
| `dependency_reports_healthy` | −25 | direct_observation | the dependency reports healthy/normal in the window |
| `dependency_is_itself_waiting` | −20 | direct_observation | the dependency itself times out on something else (it propagates, not originates) |

### `retry_amplification`: retries multiplied load on a struggling service

A retry is attributed to the services its message names. Otherwise it goes to the retrying
service's callees in the same trace.

| Factor | Points | Basis | Condition |
|---|---:|---|---|
| `retry_volume` | +20 | direct_observation | ≥ 3 retries against the target within any 10 min |
| `retry_storm` | +10 | direct_observation | ≥ 10 within 10 min |
| `multiple_clients_retrying` | +15 | direct_observation | ≥ 2 services retrying at the same time (± 10 min) |
| `target_load_increased` | +20 | direct_observation | the target reports increased request load |
| `retries_traced_to_target_failures` | +10 | explicit_link | retried requests share trace ids with target failures |
| `recovery_after_retry_reduction` | +25 | intervention | after a retry-setting change, the target recovers with no errors within 30 min |
| `retries_started_after_failures` | −10 | direct_observation | first retry is after onset (amplifier, not initiator) |

## Scoring

```
correlational = min(sum of positive temporal + service_identity points, 30)
corroborating = sum of positive explicit_link + direct_observation + intervention points
support       = correlational + corroborating
contradiction = sum of |negative points|
score         = clamp(support − contradiction, 0, 100)
if corroborating == 0: score = min(score, 30)     # timing alone never ranks
confidence    = score / 100
```

| Status | Rule |
|---|---|
| `refuted` | contradiction > 0 and contradiction ≥ support |
| `supported` | score ≥ 60, has corroborating support, contradiction ≤ 25 % of support |
| `proposed` | everything else |

Ranking: score ↓, corroborating points ↓, rule order (deployment, dependency, retry), key.
Plausible hypotheses (score ≥ 40, not refuted) that share supporting events are listed as
`related_hypotheses`; they often describe a cause and its mechanism (e.g. a config change that
shrank a DB pool, and the resulting DB timeouts).

**Evidence links**: each factor's points are added to every event it references. An event's net
points decide `supports`/`contradicts`/`neutral`, and `weight = min(1, |net| / 25)`. The rationale
lists each contributing factor and its points.

## Insufficient evidence

The outcome is `insufficient_evidence` when **no hypothesis is plausible** (score ≥ 40 and not
refuted). The result then lists explicit reasons, for example:
* no warning-or-higher telemetry;
* the best hypothesis fell below 40;
* no trace ids;
* no change records;
* a quiet primary service;
* mostly user reports.

General diagnostic checks are added. Low-scoring hypotheses remain visible as leads.

## Report

The structured report contains:
* `incident`, `outcome`, `summary`, `caveats`;
* `observations`, `correlations`, `call_edges`;
* `hypotheses` (factors, links, checks);
* `insufficient_evidence`, `missing_information`, `suggested_checks`;
* `timeline` (first 200 events, with markers and offsets from detection).

The Markdown version renders the same data. Each analysis that produces a new run creates a new
**draft** report version.

## Determinism

* Events are sorted by `(occurred_at, id)`. Every collection is built in a defined order. Datetimes
  are serialised as UTC `…Z`.
* `evidence_digest` is the SHA-256 of every input field the engine reads.
  `(incident, ENGINE_VERSION, evidence_digest)` is unique: an unchanged repeat returns the stored
  run (`reused: true`) and creates no new report.
* `result_digest` is the SHA-256 of the canonical JSON result. Two fresh databases seeded with the
  same samples produce identical digests (tested).
* Re-analysis after new evidence replaces engine hypotheses (`rule_id` set). Hypotheses entered by
  people are kept.
* Change any rule, weight, threshold or output field → bump `ENGINE_VERSION`.

## Known limitations

* Keyword patterns are English-only and conservative. Unusual wording yields no signal rather than
  a wrong one.
* `trace_order` call edges assume the callee logs its failure before the caller.
* There is no service topology input; dependencies come only from messages and traces.
