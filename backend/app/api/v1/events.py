from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query
from pydantic import AwareDatetime

from app.api.v1.deps import DbSession, PageParams
from app.models import EventLevel, EvidenceSourceType
from app.schemas import EvidenceEventRead, Page
from app.services import events as event_service
from app.services import incidents as incident_service
from app.services.events import EventFilters

router = APIRouter(prefix="/events", tags=["events"])


def event_filters(
    service: Annotated[str | None, Query(max_length=100, description="service name")] = None,
    severity: Annotated[list[EventLevel] | None, Query(description="exact severities (repeatable)")] = None,
    min_severity: Annotated[EventLevel | None, Query(description="this severity or higher")] = None,
    event_type: Annotated[list[EvidenceSourceType] | None, Query(description="repeatable")] = None,
    correlation_id: Annotated[str | None, Query(max_length=128)] = None,
    start: Annotated[AwareDatetime | None, Query(description="inclusive, ISO 8601 with offset")] = None,
    end: Annotated[AwareDatetime | None, Query(description="inclusive, ISO 8601 with offset")] = None,
    q: Annotated[str | None, Query(max_length=200, description="text contained in the message")] = None,
) -> EventFilters:
    return EventFilters(
        service=service,
        severity=severity or [],
        min_severity=min_severity,
        event_type=event_type or [],
        correlation_id=correlation_id,
        start=start,
        end=end,
        q=q,
    )


EventFilterParams = Annotated[EventFilters, Depends(event_filters)]


@router.get("", response_model=Page[EvidenceEventRead])
def search_events(
    db: DbSession,
    paging: PageParams,
    filters: EventFilterParams,
    incident_id: Annotated[int | None, Query(ge=1)] = None,
    order: Literal["asc", "desc"] = "asc",
) -> Page[EvidenceEventRead]:
    if incident_id is not None:
        incident_service.get_incident(db, incident_id)  # 404 for unknown incidents
    filters.incident_id = incident_id
    items, total = event_service.search_events(db, filters, paging.page, paging.page_size, order)
    return Page[EvidenceEventRead].build(
        [EvidenceEventRead.model_validate(e) for e in items], total, paging.page, paging.page_size
    )


@router.get("/{event_id}", response_model=EvidenceEventRead)
def get_event(event_id: Annotated[int, Path(ge=1)], db: DbSession) -> EvidenceEventRead:
    return EvidenceEventRead.model_validate(event_service.get_event(db, event_id))
