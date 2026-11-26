"""Hypothesis-generation rules. Each rule turns evidence into candidates with explicit scoring factors.

Rules (documented in docs/investigation-engine.md):
* deployment_regression - a deployment or config change introduced the failure
* dependency_timeout    - a database or downstream dependency was slow/unavailable
* retry_amplification   - client retries multiplied load on a struggling service

Insufficient evidence is decided after scoring (see engine.py), not by a rule.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.engine import signals
from app.engine.correlation import CHANGE_WINDOW, Correlations
from app.engine.model import Candidate, EventFact, Factor, IncidentFact, iso

CHANGE_LOOKBACK = timedelta(hours=2)
ONSET_AFTER_CHANGE = timedelta(minutes=15)
DEPENDENCY_WINDOW_PADDING = timedelta(minutes=5)
RETRY_WINDOW = timedelta(minutes=10)
MAX_REFS = 20


@dataclass
class Context:
    incident: IncidentFact
    events: tuple[EventFact, ...]  # sorted by (occurred_at, id)
    known_services: tuple[str, ...]
    correlations: Correlations
    onset: datetime | None  # first warning+ telemetry event


def refs(events) -> tuple[int, ...]:
    return tuple(e.id for e in list(events)[:MAX_REFS])


def _version(event: EventFact) -> str | None:
    value = (event.attributes or {}).get("version")
    return str(value) if value not in (None, "") else None


def _in_window(events, start: datetime, end: datetime, *, include_start: bool = False):
    return [e for e in events if (start <= e.occurred_at if include_start else start < e.occurred_at) and e.occurred_at <= end]


# --- deployment / configuration regression -------------------------------------------------


def _change_groups(ctx: Context) -> list[list[EventFact]]:
    """Non-rollback changes in [detected - 2h, detected], grouped per service+version when <= 30 min apart."""
    eligible = [
        e
        for e in ctx.events
        if signals.is_change(e)
        and e.service
        and not signals.is_rollback(e)
        and ctx.incident.detected_at - CHANGE_LOOKBACK <= e.occurred_at <= ctx.incident.detected_at
    ]
    grouped: dict[tuple[str, str | None], list[list[EventFact]]] = defaultdict(list)
    for event in eligible:
        clusters = grouped[(event.service, _version(event))]
        if clusters and event.occurred_at - clusters[-1][-1].occurred_at <= CHANGE_WINDOW:
            clusters[-1].append(event)
        else:
            clusters.append([event])
    return [cluster for _, clusters in sorted(grouped.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")) for cluster in clusters]


def deployment_regression(ctx: Context) -> list[Candidate]:
    candidates = []
    for group in _change_groups(ctx):
        first, anchor = group[0], group[-1]
        service = first.service
        version = _version(anchor)
        kind = "deployment" if any(e.source_type == "deployment" for e in group) else "config change"
        label = ", ".join(e.external_id or f"event {e.id}" for e in group)
        service_errors = [e for e in ctx.events if e.service == service and signals.is_error(e)]
        before = _in_window(service_errors, first.occurred_at - CHANGE_WINDOW, first.occurred_at, include_start=True)
        before = [e for e in before if e.occurred_at < first.occurred_at]
        after = _in_window(service_errors, first.occurred_at, anchor.occurred_at + CHANGE_WINDOW)
        before_duration = CHANGE_WINDOW
        after_duration = anchor.occurred_at + CHANGE_WINDOW - first.occurred_at
        before_rate = len(before) / before_duration.total_seconds() * 60
        after_rate = len(after) / after_duration.total_seconds() * 60
        factors: list[Factor] = []

        if after_rate > before_rate:
            before_minutes = before_duration.total_seconds() / 60
            after_minutes = after_duration.total_seconds() / 60
            factors.append(Factor(
                "errors_increase_after_change", 20, "service_identity",
                f"{len(after)} error events on {service} over {after_minutes:.2f} min after the change "
                f"({after_rate:.2f}/min) vs {len(before)} over the {before_minutes:.2f} min before "
                f"({before_rate:.2f}/min).",
                refs(after),
            ))
        if not after:
            factors.append(Factor(
                "no_errors_on_changed_service", -15, "direct_observation",
                f"{service} logged no error events in the 30 minutes after the change.", (first.id,),
            ))
        if ctx.onset and first.occurred_at < ctx.onset <= first.occurred_at + ONSET_AFTER_CHANGE:
            factors.append(Factor(
                "onset_follows_change", 10, "temporal",
                f"The first warning-or-higher event ({iso(ctx.onset)}) came within 15 minutes after the change; timing alone is not proof.",
                (first.id,),
            ))
        if version:
            # Only errors of the changed service itself, inside the same after-window.
            matching = [e for e in after if _version(e) == version]
            if matching:
                factors.append(Factor(
                    "errors_tagged_with_new_version", 20, "explicit_link",
                    f"{len(matching)} error events are tagged with the deployed version {version}.", refs(matching),
                ))
        callers = set(ctx.correlations.callers_of(service))
        # Traces must contain a failing (warning+) event of the changed service, as the explanation says.
        service_problem_ids = {
            e.id for e in ctx.events
            if e.service == service and signals.is_problem(e) and e.occurred_at >= first.occurred_at
        }
        caller_failures = sorted(
            {
                e
                for trace in ctx.correlations.traces_with(service_problem_ids).values()
                for e in trace
                if e.service in callers and signals.is_problem(e) and e.occurred_at >= first.occurred_at
            },
            key=lambda e: (e.occurred_at, e.id),
        )
        if caller_failures:
            factors.append(Factor(
                "caller_failures_traced_to_service", 15, "explicit_link",
                f"Requests that failed in {', '.join(sorted(callers))} share trace ids with failing {service} events.",
                refs(caller_failures),
            ))
        if before:
            factors.append(Factor(
                "errors_before_change", -20, "direct_observation",
                f"{service} already logged {len(before)} error events in the 30 minutes before the change, so the problem may predate it.",
                refs(before),
            ))

        # A rollback counts only if it names one of the change's ids or its version (whole tokens).
        # Changes with neither identifier fall back to any rollback on the same service.
        references = [e.external_id for e in group if e.external_id]
        identified = bool(references or version)
        service_rollbacks = [
            e for e in ctx.events if e.service == service and signals.is_rollback(e) and e.occurred_at > anchor.occurred_at
        ]
        rollbacks = [
            e for e in service_rollbacks
            if not identified
            or any(signals.mentions_reference(e.message, ref) for ref in references)
            or (version is not None and signals.mentions_version(e.message, version))
        ]
        if rollbacks:
            last = rollbacks[-1]
            window_end = last.occurred_at + CHANGE_WINDOW
            errors_after_rollback = _in_window(service_errors, last.occurred_at, window_end)
            recovery = [e for e in _in_window(ctx.events, last.occurred_at, window_end) if e.service == service and signals.is_recovery(e)]
            if errors_after_rollback:
                where = f"the rollback/revert at {iso(last.occurred_at)}" if identified else f"an unidentified rollback/revert on {service} at {iso(last.occurred_at)}"
                factors.append(Factor(
                    "errors_persist_after_rollback", -25, "direct_observation",
                    f"{len(errors_after_rollback)} error events on {service} continued after {where}.",
                    refs([*rollbacks, *errors_after_rollback]),
                ))
            elif recovery:
                where = f"the rollback/revert at {iso(last.occurred_at)}" if identified else f"an unidentified rollback/revert on {service} at {iso(last.occurred_at)}"
                factors.append(Factor(
                    "recovery_after_rollback", 25, "intervention",
                    f"After {where}, {service} shows recovery signals and no further errors.",
                    refs([*rollbacks, *recovery]),
                ))

        missing = []
        baseline_start = first.occurred_at - CHANGE_WINDOW
        telemetry_types = {"log", "metric", "alert", "other"}
        has_baseline = any(
            event.service == service
            and event.source_type in telemetry_types
            and baseline_start <= event.occurred_at < first.occurred_at
            for event in ctx.events
        )
        if not has_baseline:
            missing.append(
                f"No telemetry from {service} in the {CHANGE_WINDOW.total_seconds() / 60:g} minutes before {label}; "
                "the before/after comparison has no measured baseline."
            )
        if not version and kind == "deployment":
            missing.append(f"Deployment records for {service} have no version, so errors cannot be tied to the new build.")
        if not rollbacks and service_rollbacks:
            missing.append(f"A rollback on {service} was recorded but does not reference {label}, so it was not credited.")
        elif not rollbacks:
            missing.append(f"No rollback or revert of {label} was recorded, so the 'undo the change' test is unavailable.")
        candidates.append(Candidate(
            rule_id="deployment_regression",
            key=f"deployment_regression:{service}:{first.id}",
            title=f"Regression introduced by {kind} {label} on {service}",
            statement=f"The {kind} {label} applied to {service} at {iso(first.occurred_at)} introduced a fault that produced the observed failures.",
            subject=service,
            factors=factors,
            checks=[
                f"Compare {service} error rate and latency for 30 minutes before and after {label}, split by version or instance.",
                f"Review the diff of {label}{f' (version {version})' if version else ''} for changes on the failing code paths.",
                "Check whether the failures are confined to instances or requests that run the changed code/configuration.",
            ],
            missing=missing,
        ))
    return candidates


# --- database / dependency timeouts ---------------------------------------------------------


def _timeout_targets(event: EventFact, ctx: Context) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return ``(targets, ambiguous_candidates)`` for a timeout event.

    A database-worded timeout is attributed to a real database service only when exactly one
    candidate exists (the single same-prefix database, else the only known database). Otherwise it
    goes to the virtual ``"<caller> database"`` and the candidates are reported as ambiguous.
    """
    named = signals.mentioned_services(event, ctx.known_services)
    if named:
        return named, ()
    if signals.is_database_related(event) and event.service:
        databases = [s for s in ctx.known_services if signals.is_database_service(s) and s != event.service]
        prefix = event.service.split("-")[0]
        same_family = [s for s in databases if s.split("-")[0] == prefix]
        candidates = same_family or databases
        if len(candidates) == 1:
            return (candidates[0],), ()
        return (f"{event.service} database",), tuple(candidates)
    return (), ()


def dependency_timeout(ctx: Context) -> list[Candidate]:
    attributed: dict[str, list[EventFact]] = defaultdict(list)
    ambiguous: dict[str, set[str]] = defaultdict(set)
    for event in ctx.events:
        if signals.is_timeout(event):
            targets, candidates = _timeout_targets(event, ctx)
            for target in targets:
                attributed[target].append(event)
                ambiguous[target].update(candidates)

    candidates = []
    for target, timeouts in sorted(attributed.items()):
        callers = sorted({e.service for e in timeouts if e.service})
        start = timeouts[0].occurred_at - DEPENDENCY_WINDOW_PADDING
        end = timeouts[-1].occurred_at + DEPENDENCY_WINDOW_PADDING
        own_events = [e for e in ctx.events if e.service == target]
        in_window = _in_window(own_events, start, end, include_start=True)
        is_database = target.endswith(" database") or signals.is_database_service(target)
        factors = [Factor(
            "timeouts_name_dependency", 20, "explicit_link",
            f"{len(timeouts)} timeout events from {', '.join(callers)} name {target} (or its database wording) as the slow party.",
            refs(timeouts),
        )]
        if len(timeouts) >= 3:
            factors.append(Factor("repeated_timeouts", 10, "explicit_link", f"Timeouts repeated {len(timeouts)} times, not a single blip.", refs(timeouts)))
        if len(callers) >= 2:
            factors.append(Factor("multiple_callers_affected", 10, "direct_observation", f"{len(callers)} different callers time out on {target}.", refs(timeouts)))
        degraded = [e for e in in_window if signals.is_degradation(e)]
        if degraded:
            factors.append(Factor(
                "dependency_reports_degradation", 20, "direct_observation",
                f"{target}'s own telemetry shows degradation during the timeouts.", refs(degraded),
            ))
        # Breakers count only inside the dependency window; database wording only from a caller.
        breakers = [
            e for e in _in_window(ctx.events, start, end, include_start=True)
            if signals.is_circuit_open(e)
            and (
                target in signals.mentioned_services(e, ctx.known_services)
                or (is_database and signals.is_database_related(e) and e.service in callers)
            )
        ]
        if breakers:
            factors.append(Factor("circuit_breaker_opened", 10, "explicit_link", f"A circuit breaker opened for {target}.", refs(breakers)))
        timeout_ids = {e.id for e in timeouts}
        # Qualifying traces contain an attributed timeout and warning+ events from >= 2 services.
        traced = sorted(
            {
                e
                for trace in ctx.correlations.traces_with(timeout_ids).values()
                if len({x.service for x in trace if x.service and signals.is_problem(x)}) >= 2
                for e in trace
            },
            key=lambda e: (e.occurred_at, e.id),
        )
        if traced:
            factors.append(Factor(
                "user_requests_fail_on_dependency", 15, "explicit_link",
                f"Traced requests show the timeout on {target} together with failures in other services.", refs(traced),
            ))
        healthy = [e for e in in_window if signals.is_healthy(e)]
        if healthy:
            factors.append(Factor(
                "dependency_reports_healthy", -25, "direct_observation",
                f"{target} reported healthy/normal status while callers were timing out on it.", refs(healthy),
            ))
        propagating = [e for e in own_events if signals.is_timeout(e) and set(_timeout_targets(e, ctx)[0]) - {target}]
        if propagating:
            upstream = sorted({t for e in propagating for t in _timeout_targets(e, ctx)[0]} - {target})
            factors.append(Factor(
                "dependency_is_itself_waiting", -20, "direct_observation",
                f"{target} is itself timing out on {', '.join(upstream)}, so it more likely propagates the failure than originates it.",
                refs(propagating),
            ))

        missing = []
        if not own_events:
            missing.append(f"No metrics or logs from {target} itself, so its health during the incident is unknown.")
        if ambiguous[target]:
            known = sorted(ambiguous[target])
            missing.append(
                f"Timeouts on {', '.join(callers)} mention a database, but {len(known)} database services are known "
                f"({', '.join(known)}), so the engine can't tell which one."
            )
        candidates.append(Candidate(
            rule_id="dependency_timeout",
            key=f"dependency_timeout:{target}",
            title=f"{'Database' if is_database else 'Dependency'} timeouts: {target} slow or unavailable to {', '.join(callers)}",
            statement=f"{target} became slow or unavailable, so calls from {', '.join(callers)} timed out and failed.",
            subject=target,
            factors=factors,
            checks=[
                f"Check {target} saturation (connections in use, CPU, locks, slow queries) between {iso(start)} and {iso(end)}.",
                f"Review timeout and connection-pool settings in {', '.join(callers)}.",
                f"Look for changes to {target} or its configuration shortly before {iso(timeouts[0].occurred_at)}.",
            ],
            missing=missing,
        ))
    return candidates


# --- retry amplification -------------------------------------------------------------------


def _retry_targets(event: EventFact, ctx: Context) -> tuple[str, ...]:
    named = signals.mentioned_services(event, ctx.known_services)
    if named:
        return named
    if not event.service:
        return ()
    callees = set(ctx.correlations.callees_of(event.service))
    if event.correlation_id in ctx.correlations.traces:
        in_trace = {e.service for e in ctx.correlations.traces[event.correlation_id]}
        return tuple(sorted(callees & in_trace))
    return ()


def _max_in_window(events: list[EventFact], window: timedelta) -> int:
    best, start = 0, 0
    for end, event in enumerate(events):
        while event.occurred_at - events[start].occurred_at > window:
            start += 1
        best = max(best, end - start + 1)
    return best


def retry_amplification(ctx: Context) -> list[Candidate]:
    retries = [e for e in ctx.events if signals.is_retry(e)]
    attributed: dict[str, list[EventFact]] = defaultdict(list)
    for event in retries:
        for target in _retry_targets(event, ctx):
            attributed[target].append(event)

    candidates = []
    for target, target_retries in sorted(attributed.items()):
        start = target_retries[0].occurred_at
        clients = sorted({e.service for e in target_retries if e.service})
        nearby_retry_services = sorted({
            e.service for e in retries
            if e.service and start - RETRY_WINDOW <= e.occurred_at <= target_retries[-1].occurred_at + RETRY_WINDOW
        })
        peak = _max_in_window(target_retries, RETRY_WINDOW)
        factors: list[Factor] = []
        if peak >= 3:
            factors.append(Factor(
                "retry_volume", 20, "direct_observation",
                f"Up to {peak} retries against {target} within 10 minutes.", refs(target_retries),
            ))
        if peak >= 10:
            factors.append(Factor("retry_storm", 10, "direct_observation", f"{peak} retries in 10 minutes is a retry storm.", refs(target_retries)))
        if len(nearby_retry_services) >= 2:
            factors.append(Factor(
                "multiple_clients_retrying", 15, "direct_observation",
                f"{len(nearby_retry_services)} client services were retrying at the same time ({', '.join(nearby_retry_services)}).",
                refs([e for e in retries if e.service in nearby_retry_services]),
            ))
        load = [e for e in ctx.events if e.service == target and signals.is_load_increase(e)]
        if load:
            factors.append(Factor(
                "target_load_increased", 20, "direct_observation",
                f"{target} reported increased request load during the retries.", refs(load),
            ))
        traced = sorted(
            {
                e
                for trace in ctx.correlations.traces_with({e.id for e in target_retries}).values()
                for e in trace
                if e.service == target and signals.is_problem(e)
            },
            key=lambda e: (e.occurred_at, e.id),
        )
        if traced:
            factors.append(Factor(
                "retries_traced_to_target_failures", 10, "explicit_link",
                f"Retried requests share trace ids with failing {target} events.", refs([*target_retries, *traced]),
            ))
        missing = []
        retry_changes = [e for e in ctx.events if signals.changes_retry_settings(e) and ctx.onset and e.occurred_at > ctx.onset]
        for change in retry_changes:
            # Only a change that demonstrably reduces retries can earn the intervention credit.
            direction = signals.retry_change_direction(change.message)
            if direction == "unknown":
                missing.append(
                    f"Direction of retry-setting change {change.external_id or f'event {change.id}'} could not be "
                    "determined; no intervention credit given."
                )
                continue
            if direction != "decrease":
                continue
            window_end = change.occurred_at + CHANGE_WINDOW
            later_errors = [e for e in _in_window(ctx.events, change.occurred_at, window_end) if e.service == target and signals.is_error(e)]
            recovered = [e for e in _in_window(ctx.events, change.occurred_at, window_end) if e.service == target and signals.is_recovery(e)]
            if recovered and not later_errors:
                factors.append(Factor(
                    "recovery_after_retry_reduction", 25, "intervention",
                    f"After retry settings were reduced ({change.external_id or change.id}), {target} recovered with no further errors.",
                    refs([change, *recovered]),
                ))
                break
        if ctx.onset and start > ctx.onset:
            factors.append(Factor(
                "retries_started_after_failures", -10, "direct_observation",
                f"Retries began at {iso(start)}, after the first failure at {iso(ctx.onset)}: they amplified the incident rather than starting it.",
                (target_retries[0].id,),
            ))

        if not load:
            missing.append(f"Request-rate metrics for {target}, needed to measure how much the retries multiplied load.")
        candidates.append(Candidate(
            rule_id="retry_amplification",
            key=f"retry_amplification:{target}",
            title=f"Retry amplification against {target}",
            statement=f"Retries from {', '.join(clients) or 'clients'} multiplied traffic to {target}, keeping it overloaded and prolonging the failure.",
            subject=target,
            factors=factors,
            checks=[
                f"Inspect retry policies (attempts, backoff, jitter, retry budget) in {', '.join(nearby_retry_services)}.",
                f"Compare request rate to {target} against its normal baseline during the incident.",
                f"Consider a circuit breaker or retry budget in front of {target}.",
            ],
            missing=missing,
        ))
    return candidates


RULES = (deployment_regression, dependency_timeout, retry_amplification)
RULE_ORDER = tuple(rule.__name__ for rule in RULES)
