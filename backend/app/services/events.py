"""Evidence search and timeline generation (deterministic ordering: occurred_at, then id)."""

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, selectinload

from app.errors import InvalidRequestError, NotFoundError
from app.models import EventLevel, EvidenceEvent, EvidenceSourceType, Incident, Service
from app.services.normalization import LEVEL_ORDER, levels_at_or_above, normalize_service_name


@dataclass
class EventFilters:
    incident_id: int | None = None
    service: str | None = None
    severity: list[EventLevel] = field(default_factory=list)
    min_severity: EventLevel | None = None
    event_type: list[EvidenceSourceType] = field(default_factory=list)
    correlation_id: str | None = None
    start: datetime | None = None
    end: datetime | None = None
    q: str | None = None


def _filtered(filters: EventFilters) -> Select:
    if filters.start and filters.end and filters.start > filters.end:
        raise InvalidRequestError("start must not be later than end")
    stmt = select(EvidenceEvent)
    if filters.incident_id is not None:
        stmt = stmt.where(EvidenceEvent.incident_id == filters.incident_id)
    if filters.service:
        try:
            name = normalize_service_name(filters.service)
        except ValueError as exc:
            raise InvalidRequestError(str(exc)) from None
        stmt = stmt.join(Service, EvidenceEvent.service).where(Service.name == name)
    if filters.severity:
        stmt = stmt.where(EvidenceEvent.level.in_(filters.severity))
    if filters.min_severity:
        stmt = stmt.where(EvidenceEvent.level.in_(levels_at_or_above(filters.min_severity)))
    if filters.event_type:
        stmt = stmt.where(EvidenceEvent.source_type.in_(filters.event_type))
    if filters.correlation_id:
        stmt = stmt.where(EvidenceEvent.correlation_id == filters.correlation_id.strip())
    if filters.start:
        stmt = stmt.where(EvidenceEvent.occurred_at >= filters.start)
    if filters.end:
        stmt = stmt.where(EvidenceEvent.occurred_at <= filters.end)
    if filters.q:
        stmt = stmt.where(func.lower(EvidenceEvent.message).contains(filters.q.strip().lower(), autoescape=True))
    return stmt


def _with_relations(stmt: Select) -> Select:
    return stmt.options(selectinload(EvidenceEvent.service), selectinload(EvidenceEvent.evidence_import))


def search_events(
    session: Session,
    filters: EventFilters,
    page: int,
    page_size: int,
    order: Literal["asc", "desc"] = "asc",
) -> tuple[list[EvidenceEvent], int]:
    stmt = _filtered(filters)
    total = session.scalar(select(func.count()).select_from(stmt.subquery()))
    ordering = (
        (EvidenceEvent.occurred_at.asc(), EvidenceEvent.id.asc())
        if order == "asc"
        else (EvidenceEvent.occurred_at.desc(), EvidenceEvent.id.desc())
    )
    items = session.scalars(
        _with_relations(stmt).order_by(*ordering).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return list(items), total or 0


def get_event(session: Session, event_id: int) -> EvidenceEvent:
    event = session.scalar(_with_relations(select(EvidenceEvent).where(EvidenceEvent.id == event_id)))
    if event is None:
        raise NotFoundError(f"event {event_id} not found")
    return event


def build_timeline(session: Session, incident: Incident, filters: EventFilters, limit: int) -> dict:
    filters.incident_id = incident.id
    stmt = _filtered(filters)
    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    events = session.scalars(
        _with_relations(stmt).order_by(EvidenceEvent.occurred_at, EvidenceEvent.id).limit(limit)
    ).all()

    level_counts = Counter(e.level for e in events)
    type_counts = Counter(e.source_type for e in events)
    return {
        "incident_id": incident.id,
        "reference": incident.reference,
        "title": incident.title,
        "detected_at": incident.detected_at,
        "total_events": total,
        "returned_events": len(events),
        "truncated": total > len(events),
        "first_event_at": events[0].occurred_at if events else None,
        "last_event_at": events[-1].occurred_at if events else None,
        "services": sorted({e.service_name for e in events if e.service_name}),
        "severity_counts": {level.value: level_counts.get(level, 0) for level in LEVEL_ORDER},
        "event_type_counts": {t.value: type_counts.get(t, 0) for t in EvidenceSourceType},
        "entries": [
            {
                "event_id": e.id,
                "occurred_at": e.occurred_at,
                "offset_seconds": int((e.occurred_at - incident.detected_at).total_seconds()),
                "event_type": e.source_type,
                "severity": e.level,
                "service": e.service_name,
                "message": e.message,
                "correlation_id": e.correlation_id,
                "external_id": e.external_id,
            }
            for e in events
        ],
    }
