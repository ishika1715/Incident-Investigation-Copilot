from dataclasses import dataclass
from datetime import datetime
from uuid import uuid4

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, selectinload

from app.errors import InvalidRequestError, NotFoundError
from app.models import Incident, IncidentStatus, Service, Severity
from app.schemas.incident import IncidentCreate
from app.services.catalog import get_or_create_services
from app.services.normalization import normalize_service_name


def format_reference(incident_id: int) -> str:
    return f"INC-{incident_id:04d}"


def create_incident(session: Session, data: IncidentCreate) -> Incident:
    values = data.model_dump(exclude={"primary_service"})
    if data.primary_service:
        name = data.primary_service  # already normalised by IncidentCreate
        values["primary_service"] = get_or_create_services(session, {name})[name]
    # The reference is derived from the id, which only exists after the first flush.
    incident = Incident(reference=f"PENDING-{uuid4().hex}", **values)
    session.add(incident)
    session.flush()
    incident.reference = format_reference(incident.id)
    session.flush()
    return incident


def get_incident(session: Session, incident_id: int) -> Incident:
    incident = session.scalar(
        select(Incident).where(Incident.id == incident_id).options(selectinload(Incident.primary_service))
    )
    if incident is None:
        raise NotFoundError(f"incident {incident_id} not found")
    return incident


@dataclass
class IncidentFilters:
    status: list[IncidentStatus] | None = None
    severity: list[Severity] | None = None
    service: str | None = None
    q: str | None = None
    detected_from: datetime | None = None
    detected_to: datetime | None = None


def _filtered(filters: IncidentFilters) -> Select:
    if filters.detected_from and filters.detected_to and filters.detected_from > filters.detected_to:
        raise InvalidRequestError("detected_from must not be later than detected_to")
    stmt = select(Incident)
    if filters.status:
        stmt = stmt.where(Incident.status.in_(filters.status))
    if filters.severity:
        stmt = stmt.where(Incident.severity.in_(filters.severity))
    if filters.service:
        try:
            name = normalize_service_name(filters.service)
        except ValueError as exc:
            raise InvalidRequestError(str(exc)) from None
        stmt = stmt.join(Service, Incident.primary_service).where(Service.name == name)
    if filters.q:
        needle = filters.q.strip().lower()
        stmt = stmt.where(
            func.lower(Incident.title).contains(needle, autoescape=True)
            | func.lower(func.coalesce(Incident.summary, "")).contains(needle, autoescape=True)
            | (func.lower(Incident.reference) == needle)
        )
    if filters.detected_from:
        stmt = stmt.where(Incident.detected_at >= filters.detected_from)
    if filters.detected_to:
        stmt = stmt.where(Incident.detected_at <= filters.detected_to)
    return stmt


def list_incidents(
    session: Session, filters: IncidentFilters, page: int, page_size: int
) -> tuple[list[Incident], int]:
    stmt = _filtered(filters)
    total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    items = session.scalars(
        stmt.options(selectinload(Incident.primary_service))
        .order_by(Incident.detected_at.desc(), Incident.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return list(items), total or 0
