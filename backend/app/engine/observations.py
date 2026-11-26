"""Evidence-based observations: statements that restate the evidence without inferring causes.

Hypotheses (inferences) live in rules.py; the report keeps the two clearly separate.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass

from app.engine import signals
from app.engine.correlation import Correlations
from app.engine.model import EngineInput, iso


@dataclass(frozen=True)
class Observation:
    id: str
    kind: str
    statement: str
    event_ids: tuple[int, ...]

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "statement": self.statement, "event_ids": list(self.event_ids)}


def _n(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _refs(events, limit: int = 20) -> tuple[int, ...]:
    return tuple(e.id for e in events[:limit])


def build_observations(
    data: EngineInput,
    events,
    correlations: Correlations,
    excluded_onset_events=(),
    onset_window_start=None,
) -> list[Observation]:
    found: list[tuple[str, str, tuple[int, ...]]] = []
    detected = data.incident.detected_at

    if events:
        services = sorted({e.service for e in events if e.service})
        found.append((
            "evidence_summary",
            f"{_n(len(events), 'event')} from {_n(len(services), 'service')} between {iso(events[0].occurred_at)} "
            f"and {iso(events[-1].occurred_at)}; the incident was detected at {iso(detected)}.",
            (),
        ))
    else:
        found.append(("evidence_summary", "No evidence events have been imported for this incident.", ()))

    if excluded_onset_events and onset_window_start is not None:
        excluded = sorted(excluded_onset_events, key=lambda event: (event.occurred_at, event.id))
        found.append((
            "excluded_from_onset",
            f"{_n(len(excluded), 'warning-or-higher event')} before {iso(onset_window_start)} "
            "were excluded from onset detection.",
            _refs(excluded),
        ))

    problems_by_service = defaultdict(list)
    for event in events:
        if signals.is_problem(event):
            problems_by_service[event.service or "(no service)"].append(event)
    for service, problem_events in sorted(problems_by_service.items()):
        levels = Counter(e.level for e in problem_events)
        breakdown = ", ".join(f"{levels[lvl]} {lvl}" for lvl in reversed(signals.LEVELS) if levels[lvl])
        found.append((
            "service_problems",
            f"{service} reported {_n(len(problem_events), 'warning-or-higher event')} ({breakdown}) between "
            f"{iso(problem_events[0].occurred_at)} and {iso(problem_events[-1].occurred_at)}.",
            _refs(problem_events),
        ))

    for event in events:
        if signals.is_change(event):
            kind = "rollback" if signals.is_rollback(event) else "change"
            when = "before" if event.occurred_at <= detected else "after"
            label = event.external_id or f"event {event.id}"
            found.append((
                kind,
                f"{event.source_type.replace('_', ' ').capitalize()} {label} on {event.service or 'an unspecified service'} "
                f"at {iso(event.occurred_at)} ({when} detection): {event.message}",
                (event.id,),
            ))

    for event in events:
        if event.source_type == "alert" and signals.at_least(event, "warning"):
            found.append(("alert", f"Alert on {event.service or 'an unspecified service'} at {iso(event.occurred_at)}: {event.message}", (event.id,)))

    for kind, predicate, label in (
        ("timeouts", signals.is_timeout, "timeout"),
        ("retries", signals.is_retry, "retry"),
    ):
        by_service = defaultdict(list)
        for event in events:
            if predicate(event):
                by_service[event.service or "(no service)"].append(event)
        for service, matched in sorted(by_service.items()):
            found.append((kind, f"{service} logged {_n(len(matched), label + ' event')}.", _refs(matched)))

    for event in events:
        if signals.is_healthy(event):
            found.append((
                "healthy_signal",
                f"{event.service or 'An unspecified service'} reported normal/healthy status at {iso(event.occurred_at)}: {event.message}",
                (event.id,),
            ))

    tickets = [e for e in events if e.source_type == "ticket"]
    if tickets:
        found.append(("user_reports", f"{_n(len(tickets), 'user or support report')} recorded.", _refs(tickets)))

    for group in correlations.groups:
        if group.kind == "trace":
            found.append(("trace", group.description, group.event_ids))

    return [Observation(f"obs-{n:03d}", kind, statement, ids) for n, (kind, statement, ids) in enumerate(found, start=1)]
