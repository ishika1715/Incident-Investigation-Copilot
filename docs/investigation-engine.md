# Investigation engine (v1.2.0)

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
| onset | the earliest problem event in the inclusive interval from `detected_at - 2 hours` through `detected_at` |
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

For a candidate (including a grouped rollout), the before window is `[first change - 30 min,
first change)` and the after window is `(first change, last change + 30 min]`. The engine divides
the service's error-event count in each window by that window's actual duration in minutes. The
increase factor is added only when the unrounded after rate is strictly greater than the unrounded
before rate; equal rates do not count as an increase. Explanations show each count, per-minute
rate, and window duration to two decimal places. A missing same-service telemetry baseline in the
before window is reported as missing information; that note does not itself change scores or
factors. Baseline telemetry includes `log`, `metric`, `alert`, and `other` events at any severity,
and excludes tickets and deployment/configuration-change records.

| Factor | Points | Basis | Condition |
|---|---:|---|---|
| `errors_increase_after_change` | +20 | service_identity | the service's error events per minute are strictly higher after than before the change; rates use the actual before/after window durations |
| `onset_follows_change` | +10 | temporal | the bounded onset is ≤ 15 min after the change |
| `errors_tagged_with_new_version` | +20 | explicit_link | error events **of the changed service**, inside the after window (first change → last change + 30 min), carry `attributes.version` equal to the deployed version |
| `caller_failures_traced_to_service` | +15 | explicit_link | callers' failures share trace ids with **failing (warning+)** events of the service after the change |
| `recovery_after_rollback` | +25 | intervention | after the last **matching** rollback/revert, recovery signals and no errors within 30 min |
| `errors_before_change` | −20 | direct_observation | errors on the service in the 30 min before the change |
| `errors_persist_after_rollback` | −25 | direct_observation | errors within 30 min after the last **matching** rollback/revert |
| `no_errors_on_changed_service` | −15 | direct_observation | no errors on the service within 30 min after the change |

**Rollback matching.** A rollback/revert on the service counts for a change only if its message
names one of the change's reference ids (`event_id`, e.g. `CHG-4471`) or its deployed version, as a
**whole token**: ids are matched case-insensitively and must not touch a letter, digit, `_` or
`-` (`DEP-12` does not match `DEP-123`, `XDEP-12` or `DEP-12-hotfix`); versions may carry a
`v` prefix and must not be part of a longer version (`2.1` does not match `12.1`, `2.10`, `2.1.5`,
`2.1-rc1`, `build-2.1`). If the change has neither an id nor a version, any rollback on the same
service counts and the explanation calls it *unidentified*. Rollbacks that do not match are not
credited, and the missing information says so.

### `dependency_timeout`: a database or dependency was slow or unavailable

Each timeout is attributed to the services its message names. Failing that, database wording is
attributed to a real database service (`*-db`, `*-database`, …) **only when exactly one candidate
exists**: the single database in the caller's family (`payments-api` → `payments-db`), or, if none
shares the prefix, the only database service known. With zero or several candidates it goes to a
virtual "`<caller> database`"; when several were possible, the missing information lists them. One
timeout therefore never implicates several databases. Timeouts that name no dependency create no
hypothesis. The window is the first to last attributed timeout, ± 5 min.

| Factor | Points | Basis | Condition |
|---|---:|---|---|
| `timeouts_name_dependency` | +20 | explicit_link | ≥ 1 timeout attributed to the dependency |
| `repeated_timeouts` | +10 | explicit_link | ≥ 3 such timeouts |
| `multiple_callers_affected` | +10 | direct_observation | ≥ 2 distinct callers |
| `dependency_reports_degradation` | +20 | direct_observation | the dependency's own warning+ metric/alert in the window |
| `circuit_breaker_opened` | +10 | explicit_link | "circuit breaker open" **inside the window**, naming it (for databases also: database wording logged by one of the callers) |
| `user_requests_fail_on_dependency` | +15 | explicit_link | a trace contains an attributed timeout **and warning+ events from ≥ 2 services** |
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
| `recovery_after_retry_reduction` | +25 | intervention | after a retry-setting change **that reduces retries**, the target recovers with no errors within 30 min |
| `retries_started_after_failures` | −10 | direct_observation | first retry is after onset (amplifier, not initiator) |

**Retry-change direction.** A retry-setting change earns the intervention credit only if its
direction is `decrease`:
1. If the message contains **exactly one** valid numeric comparison `A -> B` (also `→`, `=>`,
   `to`) between standalone integers, it decides: `B < A` decrease, `B > A` increase, `A = B`
   unknown. Decimals, versions and negative numbers (`1.5`, `1.2 -> 1.3`, `-1`) are not valid
   comparisons.
2. Otherwise (no valid comparison, or several/chained ones such as `5 -> 1 -> 3`), wording decides:
   only `lower(ed)`/`reduce(d)`/`decrease(d)`/`limit(ed)`/`disable(d)` → decrease; only
   `raise(d)`/`increase(d)`/`enable(d)` → increase; both or neither → unknown.

`increase` earns nothing; `unknown` earns nothing and is listed in the missing information.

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

## Outcomes and evidence sufficiency

Outcome classification considers all imported qualifying problem telemetry, not only telemetry
inside the separate two-hour onset window. Qualifying problem telemetry is a `log`, `metric`,
`alert`, or `other` event at warning severity or higher. Tickets and deployment/configuration
change records are excluded. Error telemetry uses the same event types at error severity or higher.

The outcome is `hypotheses_ranked` when at least one hypothesis scores 40 or higher and is not
refuted. If none qualifies, the outcome is `inconclusive` when there are at least three qualifying
problem events and at least one qualifying error event. Otherwise, it is `insufficient_evidence`.
The `inconclusive` details include `problem_event_count`, `error_event_count`, reasons, and
deterministically grouped top messages. Explanations distinguish hypotheses below the score
threshold from hypotheses excluded because they were refuted. Both non-ranked outcomes include
general diagnostic checks; low-scoring hypotheses remain visible as leads.

## Report

The structured report contains:
* `incident` (including `detected_at`, `onset_at`, and `onset_window_start`), `outcome`, `summary`, `caveats`;
* `observations`, `correlations`, `call_edges`;
* `hypotheses` (factors, links, checks);
* `insufficient_evidence` or `inconclusive` details as applicable, `missing_information`, `suggested_checks`;
* `timeline` (first 200 events, with markers and offsets from detection).

`onset_window_start` is `detected_at - 2 hours`. If there is no qualifying problem event in the
inclusive onset interval, `onset_at` is null and missing information says that no warning-or-higher
telemetry was found within two hours before detection. Older qualifying problem events remain
visible as a deterministic `excluded_from_onset` observation; they do not establish onset. The
generic baseline check uses the bounded onset when present and `detected_at` when it is absent.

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
* Retry-direction wording ignores negation ("retries not reduced" reads as a decrease).
* There is no service topology input; dependencies come only from messages and traces.
