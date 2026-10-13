from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query, Request, status
from pydantic import AwareDatetime
from starlette.concurrency import run_in_threadpool

from app.api.v1.deps import AppSettings, DbSession, PageParams
from app.api.v1.events import EventFilterParams
from app.errors import PayloadTooLargeError
from app.models import EvidenceImport, IncidentStatus, Severity
from app.schemas import (
    EvidenceEventRead,
    EvidenceImportRead,
    ImportSummary,
    IncidentCreate,
    IncidentRead,
    Page,
    TimelineRead,
)
from app.services import events as event_service
from app.services import incidents as incident_service
from app.services.ingestion import MAX_REPORTED_DUPLICATES, detect_format, import_evidence

router = APIRouter(prefix="/incidents", tags=["incidents"])

IncidentId = Annotated[int, Path(ge=1)]


@router.post("", response_model=IncidentRead, status_code=status.HTTP_201_CREATED)
def create_incident(payload: IncidentCreate, db: DbSession) -> IncidentRead:
    incident = incident_service.create_incident(db, payload)
    db.commit()
    return IncidentRead.model_validate(incident_service.get_incident(db, incident.id))


@router.get("", response_model=Page[IncidentRead])
def list_incidents(
    db: DbSession,
    paging: PageParams,
    status_: Annotated[list[IncidentStatus] | None, Query(alias="status")] = None,
    severity: Annotated[list[Severity] | None, Query()] = None,
    service: Annotated[str | None, Query(max_length=100, description="primary service name")] = None,
    q: Annotated[str | None, Query(max_length=200, description="text in title/summary, or exact reference")] = None,
    detected_from: AwareDatetime | None = None,
    detected_to: AwareDatetime | None = None,
) -> Page[IncidentRead]:
    filters = incident_service.IncidentFilters(status_, severity, service, q, detected_from, detected_to)
    items, total = incident_service.list_incidents(db, filters, paging.page, paging.page_size)
    return Page[IncidentRead].build(
        [IncidentRead.model_validate(i) for i in items], total, paging.page, paging.page_size
    )


@router.get("/{incident_id}", response_model=IncidentRead)
def get_incident(incident_id: IncidentId, db: DbSession) -> IncidentRead:
    return IncidentRead.model_validate(incident_service.get_incident(db, incident_id))


async def _read_body_limited(request: Request, max_bytes: int) -> bytes:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > max_bytes:
        raise PayloadTooLargeError(f"file exceeds the {max_bytes}-byte upload limit")
    received = bytearray()
    async for chunk in request.stream():
        received.extend(chunk)
        if len(received) > max_bytes:
            raise PayloadTooLargeError(f"file exceeds the {max_bytes}-byte upload limit")
    return bytes(received)


@router.post(
    "/{incident_id}/imports",
    response_model=ImportSummary,
    status_code=status.HTTP_201_CREATED,
    summary="Import evidence from a JSON or CSV file",
    description=(
        "Send the raw file as the request body with `Content-Type: application/json` or `text/csv`. "
        "The import is atomic: any invalid record rejects the whole file with per-record errors. "
        "Duplicates are skipped and reported. See docs/ingestion.md for the format and rules."
    ),
    responses={
        404: {"description": "Unknown incident"},
        413: {"description": "File larger than IIC_MAX_UPLOAD_BYTES"},
        415: {"description": "Unsupported Content-Type"},
        422: {"description": "Malformed file or invalid records; nothing imported"},
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {"schema": {"type": "array", "items": {"type": "object"}}},
                "text/csv": {"schema": {"type": "string"}},
            },
        }
    },
)
async def import_evidence_file(
    incident_id: IncidentId,
    request: Request,
    db: DbSession,
    settings: AppSettings,
    filename: Annotated[str | None, Query(max_length=255, description="original file name, stored as provenance")] = None,
    timezone: Annotated[
        str | None, Query(max_length=64, description="IANA zone for timestamps without an offset, e.g. Asia/Kolkata")
    ] = None,
) -> ImportSummary:
    file_format = detect_format(request.headers.get("content-type"))
    incident = await run_in_threadpool(incident_service.get_incident, db, incident_id)
    data = await _read_body_limited(request, settings.max_upload_bytes)

    def _import() -> ImportSummary:
        outcome = import_evidence(
            db,
            incident,
            data,
            file_format,
            filename=filename,
            timezone_name=timezone,
            max_records=settings.max_import_records,
        )
        db.commit()
        return ImportSummary(
            evidence_import=EvidenceImportRead.model_validate(outcome.evidence_import),
            duplicates=[d.__dict__ for d in outcome.duplicates[:MAX_REPORTED_DUPLICATES]],
            duplicates_truncated=len(outcome.duplicates) > MAX_REPORTED_DUPLICATES,
            out_of_order_records=outcome.out_of_order_records,
            earliest_event_at=outcome.earliest_event_at,
            latest_event_at=outcome.latest_event_at,
            identical_file_previously_imported=outcome.identical_file_previously_imported,
        )

    return await run_in_threadpool(_import)


@router.get("/{incident_id}/imports", response_model=list[EvidenceImportRead])
def list_imports(incident_id: IncidentId, db: DbSession) -> list[EvidenceImport]:
    return incident_service.get_incident(db, incident_id).imports


@router.get("/{incident_id}/events", response_model=Page[EvidenceEventRead])
def list_incident_events(
    incident_id: IncidentId,
    db: DbSession,
    paging: PageParams,
    filters: EventFilterParams,
    order: Literal["asc", "desc"] = "asc",
) -> Page[EvidenceEventRead]:
    incident_service.get_incident(db, incident_id)
    filters.incident_id = incident_id
    items, total = event_service.search_events(db, filters, paging.page, paging.page_size, order)
    return Page[EvidenceEventRead].build(
        [EvidenceEventRead.model_validate(e) for e in items], total, paging.page, paging.page_size
    )


@router.get("/{incident_id}/timeline", response_model=TimelineRead)
def get_timeline(
    incident_id: IncidentId,
    db: DbSession,
    filters: EventFilterParams,
    limit: Annotated[int, Query(ge=1, le=5000, description="maximum entries returned")] = 1000,
) -> dict:
    incident = incident_service.get_incident(db, incident_id)
    return event_service.build_timeline(db, incident, filters, limit)

