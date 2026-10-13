from typing import Any

from pydantic import AwareDatetime, Field

from app.models.enums import AnalysisOutcome
from app.schemas.common import ORMReadModel


class AnalysisRunRead(ORMReadModel):
    id: int
    incident_id: int
    engine_version: str
    evidence_digest: str = Field(description="SHA-256 of every input the engine read")
    result_digest: str = Field(description="SHA-256 of the canonical result; equal digests mean identical results")
    event_count: int
    outcome: AnalysisOutcome
    result: dict[str, Any]
    created_at: AwareDatetime


class AnalysisResponse(AnalysisRunRead):
    reused: bool = Field(description="true when unchanged evidence and engine version returned a stored run")
    report_version: int | None
