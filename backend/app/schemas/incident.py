from datetime import UTC, datetime
from typing import Self

from pydantic import AwareDatetime, Field, field_validator, model_validator

from app.models.enums import IncidentStatus, Severity
from app.schemas.common import APIModel, ORMReadModel
from app.services.normalization import normalize_service_name


class IncidentCreate(APIModel):
    # ``reference`` is not accepted from clients; the API will assign it.
    title: str = Field(min_length=1, max_length=200)
    summary: str | None = None
    severity: Severity
    status: IncidentStatus = IncidentStatus.OPEN
    # Service name; normalised (e.g. "Payments API" -> "payments-api") and created if new.
    primary_service: str | None = Field(default=None, max_length=100)
    detected_at: AwareDatetime
    mitigated_at: AwareDatetime | None = None
    resolved_at: AwareDatetime | None = None

    @field_validator("detected_at", "mitigated_at", "resolved_at")
    @classmethod
    def _to_utc(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(UTC) if value else None

    @field_validator("primary_service")
    @classmethod
    def _normalize_service(cls, value: str | None) -> str | None:
        return normalize_service_name(value) if value else None

    @model_validator(mode="after")
    def _check_timeline(self) -> Self:
        for field in ("mitigated_at", "resolved_at"):
            value = getattr(self, field)
            if value is not None and value < self.detected_at:
                raise ValueError(f"{field} must not be earlier than detected_at")
        return self


class IncidentRead(ORMReadModel):
    id: int
    reference: str
    title: str
    summary: str | None
    severity: Severity
    status: IncidentStatus
    primary_service_id: int | None
    primary_service_name: str | None
    detected_at: AwareDatetime
    mitigated_at: AwareDatetime | None
    resolved_at: AwareDatetime | None
    evidence_count: int
    created_at: AwareDatetime
    updated_at: AwareDatetime
