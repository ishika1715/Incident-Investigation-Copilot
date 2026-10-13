from typing import Any

from pydantic import AwareDatetime, Field

from app.models.enums import EvidenceRelation, HypothesisStatus
from app.schemas.common import APIModel, ORMReadModel


class HypothesisCreate(APIModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = None
    status: HypothesisStatus = HypothesisStatus.PROPOSED
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)


class HypothesisRead(ORMReadModel):
    id: int
    incident_id: int
    title: str
    description: str | None
    status: HypothesisStatus
    confidence: float
    analysis_run_id: int | None = None
    rule_id: str | None = None
    rank: int | None = None
    score: int | None = None
    score_breakdown: dict[str, Any] | None = None
    created_at: AwareDatetime
    updated_at: AwareDatetime


class HypothesisEvidenceCreate(APIModel):
    evidence_event_id: int = Field(gt=0)
    relation: EvidenceRelation
    weight: float = Field(default=1.0, ge=0.0, le=1.0)
    rationale: str | None = None


class HypothesisEvidenceRead(ORMReadModel):
    id: int
    incident_id: int
    hypothesis_id: int
    evidence_event_id: int
    relation: EvidenceRelation
    weight: float
    rationale: str | None
    created_at: AwareDatetime


class HypothesisDetail(HypothesisRead):
    evidence_links: list[HypothesisEvidenceRead]
