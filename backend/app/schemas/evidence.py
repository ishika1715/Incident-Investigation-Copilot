from datetime import datetime
from typing import Any

from pydantic import AwareDatetime, BaseModel, Field

from app.models.enums import EventLevel, EvidenceSourceType, ImportFormat
from app.schemas.common import APIModel, ORMReadModel


class EvidenceEventCreate(APIModel):
    service_id: int | None = Field(default=None, gt=0)
    source_type: EvidenceSourceType
    level: EventLevel = EventLevel.INFO
    occurred_at: AwareDatetime
    message: str = Field(min_length=1)
    correlation_id: str | None = Field(default=None, max_length=128)
    external_id: str | None = Field(default=None, max_length=255)
    attributes: dict[str, Any] | None = None


class ProvenanceRead(BaseModel):
    import_id: int | None
    filename: str | None
    record: int | None = Field(description="1-based position of the record in the uploaded file")
    original_timestamp: str | None
    original_severity: str | None
    original_event_type: str | None


class EvidenceEventRead(ORMReadModel):
    id: int
    incident_id: int
    occurred_at: AwareDatetime
    source_type: EvidenceSourceType
    level: EventLevel
    service_id: int | None
    service_name: str | None
    message: str
    correlation_id: str | None
    external_id: str | None
    attributes: dict[str, Any] | None
    provenance: ProvenanceRead
    created_at: AwareDatetime


class EvidenceImportRead(ORMReadModel):
    id: int
    incident_id: int
    filename: str
    file_format: ImportFormat
    content_sha256: str
    size_bytes: int
    timezone_hint: str | None
    total_records: int
    imported_count: int
    duplicate_count: int
    created_at: AwareDatetime


class DuplicateRecordRead(BaseModel):
    record: int
    reason: str = Field(description="duplicate_in_file | already_imported")
    duplicate_of_record: int | None = None
    duplicate_of_event_id: int | None = None


class ImportSummary(BaseModel):
    evidence_import: EvidenceImportRead
    duplicates: list[DuplicateRecordRead]
    duplicates_truncated: bool
    out_of_order_records: int = Field(
        description="records whose timestamp is earlier than a record before them in the file"
    )
    earliest_event_at: datetime | None
    latest_event_at: datetime | None
    identical_file_previously_imported: bool


class TimelineEntry(BaseModel):
    event_id: int
    occurred_at: datetime
    offset_seconds: int = Field(description="seconds relative to incident detected_at (negative = before)")
    event_type: EvidenceSourceType
    severity: EventLevel
    service: str | None
    message: str
    correlation_id: str | None
    external_id: str | None


class TimelineRead(BaseModel):
    incident_id: int
    reference: str
    title: str
    detected_at: datetime
    total_events: int
    returned_events: int
    truncated: bool
    first_event_at: datetime | None
    last_event_at: datetime | None
    services: list[str]
    severity_counts: dict[str, int]
    event_type_counts: dict[str, int]
    entries: list[TimelineEntry]
