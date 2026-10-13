"""Event correlation.

Three kinds of groups, each labelled with the basis it rests on:

* ``trace``         - events sharing an explicit ``correlation_id`` (request/trace id).
* ``service_burst`` - warning+ events of the same service and event type no more than
                      BURST_GAP apart (service identity + event type + bounded proximity).
* ``change_window`` - warning+ events on a changed service within CHANGE_WINDOW after the change.
                      Purely temporal; flagged with a caveat and never treated as causation.

Call edges (``caller -> callee``) are inferred from explicit evidence only: a problem message
naming another service, or the order of first failures inside one trace (the callee fails first).
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.engine import signals
from app.engine.model import EventFact, iso

BURST_GAP = timedelta(minutes=5)
CHANGE_WINDOW = timedelta(minutes=30)
TEMPORAL_CAVEAT = "Grouped by time only; co-occurrence does not show that one event caused another."


@dataclass(frozen=True)
class CorrelationGroup:
    id: str
    kind: str
    basis: tuple[str, ...]
    event_ids: tuple[int, ...]
    services: tuple[str, ...]
    start: datetime
    end: datetime
    description: str
    caveat: str | None = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "basis": list(self.basis),
            "event_ids": list(self.event_ids),
            "services": list(self.services),
            "start": iso(self.start),
            "end": iso(self.end),
            "description": self.description,
            "caveat": self.caveat,
        }


@dataclass(frozen=True)
class CallEdge:
    caller: str
    callee: str
    basis: str  # "message_mention" | "trace_order"
    event_ids: tuple[int, ...]

    def to_dict(self) -> dict:
        return {"caller": self.caller, "callee": self.callee, "basis": self.basis, "event_ids": list(self.event_ids)}


@dataclass
class Correlations:
    traces: dict[str, tuple[EventFact, ...]]
    groups: list[CorrelationGroup]
    edges: list[CallEdge]

    def callers_of(self, service: str) -> tuple[str, ...]:
        return tuple(sorted({e.caller for e in self.edges if e.callee == service}))

    def callees_of(self, service: str) -> tuple[str, ...]:
        return tuple(sorted({e.callee for e in self.edges if e.caller == service}))

    def traces_with(self, event_ids: set[int]) -> dict[str, tuple[EventFact, ...]]:
        return {cid: evs for cid, evs in self.traces.items() if any(e.id in event_ids for e in evs)}


def _services(events) -> tuple[str, ...]:
    return tuple(sorted({e.service for e in events if e.service}))


def _clusters(events: list[EventFact], gap: timedelta) -> list[list[EventFact]]:
    clusters: list[list[EventFact]] = []
    for event in events:
        if clusters and event.occurred_at - clusters[-1][-1].occurred_at <= gap:
            clusters[-1].append(event)
        else:
            clusters.append([event])
    return clusters


def _call_edges(events: tuple[EventFact, ...], traces: dict[str, tuple[EventFact, ...]], known) -> list[CallEdge]:
    found: dict[tuple[str, str], tuple[str, set[int]]] = {}

    def add(caller: str, callee: str, basis: str, event_ids: set[int]) -> None:
        if caller == callee:
            return
        current_basis, ids = found.get((caller, callee), (basis, set()))
        # An explicit mention outranks inference from ordering.
        chosen = "message_mention" if "message_mention" in (current_basis, basis) else basis
        found[(caller, callee)] = (chosen, ids | event_ids)

    for event in events:
        if event.service and signals.is_problem(event):
            for callee in signals.mentioned_services(event, known):
                add(event.service, callee, "message_mention", {event.id})

    for trace_events in traces.values():
        first_problem: dict[str, EventFact] = {}
        for event in trace_events:  # already chronological
            if event.service and signals.is_problem(event) and event.service not in first_problem:
                first_problem[event.service] = event
        if len(first_problem) < 2:
            continue
        origin = min(first_problem.values(), key=lambda e: (e.occurred_at, e.id))
        for service, event in sorted(first_problem.items()):
            if service != origin.service and (origin.service, service) not in found:
                add(service, origin.service, "trace_order", {event.id, origin.id})

    return [
        CallEdge(caller, callee, basis, tuple(sorted(ids)))
        for (caller, callee), (basis, ids) in sorted(found.items())
    ]


def correlate(events: tuple[EventFact, ...], known_services: tuple[str, ...]) -> Correlations:
    """``events`` must be sorted by (occurred_at, id)."""
    by_trace: dict[str, list[EventFact]] = defaultdict(list)
    for event in events:
        if event.correlation_id:
            by_trace[event.correlation_id].append(event)
    traces = {cid: tuple(evs) for cid, evs in sorted(by_trace.items()) if len(evs) >= 2}

    groups: list[CorrelationGroup] = []
    for cid, trace_events in traces.items():
        services = _services(trace_events)
        groups.append(
            CorrelationGroup(
                id=f"trace:{cid}",
                kind="trace",
                basis=("explicit_id",),
                event_ids=tuple(e.id for e in trace_events),
                services=services,
                start=trace_events[0].occurred_at,
                end=trace_events[-1].occurred_at,
                description=f"Request {cid} links {len(trace_events)} events across {', '.join(services) or 'unknown services'}.",
            )
        )

    by_service_type: dict[tuple[str, str], list[EventFact]] = defaultdict(list)
    for event in events:
        if event.service and signals.is_problem(event):
            by_service_type[(event.service, event.source_type)].append(event)
    for (service, source_type), service_events in sorted(by_service_type.items()):
        for n, cluster in enumerate(_clusters(service_events, BURST_GAP), start=1):
            if len(cluster) < 2:
                continue
            groups.append(
                CorrelationGroup(
                    id=f"burst:{service}:{source_type}:{n}",
                    kind="service_burst",
                    basis=("service_identity", "event_type", "temporal_proximity"),
                    event_ids=tuple(e.id for e in cluster),
                    services=(service,),
                    start=cluster[0].occurred_at,
                    end=cluster[-1].occurred_at,
                    description=f"{len(cluster)} warning-or-higher {source_type} events from {service} "
                    f"with no gap over {int(BURST_GAP.total_seconds() // 60)} minutes.",
                    caveat=TEMPORAL_CAVEAT,
                )
            )

    for change in events:
        if not (signals.is_change(change) and change.service) or signals.is_rollback(change):
            continue
        following = [
            e
            for e in events
            if e.service == change.service
            and signals.is_problem(e)
            and change.occurred_at < e.occurred_at <= change.occurred_at + CHANGE_WINDOW
        ]
        if following:
            groups.append(
                CorrelationGroup(
                    id=f"change:{change.id}",
                    kind="change_window",
                    basis=("service_identity", "temporal_proximity"),
                    event_ids=(change.id, *(e.id for e in following)),
                    services=(change.service,),
                    start=change.occurred_at,
                    end=following[-1].occurred_at,
                    description=f"{len(following)} warning-or-higher events on {change.service} within "
                    f"{int(CHANGE_WINDOW.total_seconds() // 60)} minutes after change "
                    f"{change.external_id or change.id}.",
                    caveat=TEMPORAL_CAVEAT,
                )
            )

    return Correlations(traces=traces, groups=groups, edges=_call_edges(events, traces, known_services))
