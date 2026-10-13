from typing import Any

from pydantic import AwareDatetime, Field

from app.models.enums import ReportStatus
from app.schemas.common import APIModel, ORMReadModel


class InvestigationReportCreate(APIModel):
    title: str = Field(min_length=1, max_length=200)
    summary: str | None = None
    root_cause: str | None = None
    content_markdown: str = ""


class InvestigationReportRead(ORMReadModel):
    id: int
    incident_id: int
    version: int
    status: ReportStatus
    title: str
    summary: str | None
    root_cause: str | None
    content_markdown: str
    generated_at: AwareDatetime
    finalized_at: AwareDatetime | None
    analysis_run_id: int | None = None
    structured_content: dict[str, Any] | None = None
    created_at: AwareDatetime
    updated_at: AwareDatetime


class InvestigationReportSummary(ORMReadModel):
    id: int
    incident_id: int
    version: int
    status: ReportStatus
    title: str
    summary: str | None
    analysis_run_id: int | None
    generated_at: AwareDatetime
