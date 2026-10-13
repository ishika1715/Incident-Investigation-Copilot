"""SQLAlchemy models. Importing this package registers every table on ``Base.metadata``."""

from sqlalchemy import func, select
from sqlalchemy.orm import column_property

from app.models.analysis import AnalysisRun
from app.models.base import Base
from app.models.enums import (
    AnalysisOutcome,
    EventLevel,
    EvidenceRelation,
    EvidenceSourceType,
    HypothesisStatus,
    ImportFormat,
    IncidentStatus,
    ReportStatus,
    Severity,
)
from app.models.evidence import EvidenceEvent
from app.models.evidence_import import EvidenceImport
from app.models.hypothesis import Hypothesis, HypothesisEvidence
from app.models.incident import Incident
from app.models.report import InvestigationReport
from app.models.service import Service

# Defined here because it needs both Incident and EvidenceEvent; loaded with every incident query.
Incident.evidence_count = column_property(
    select(func.count(EvidenceEvent.id))
    .where(EvidenceEvent.incident_id == Incident.id)
    .correlate_except(EvidenceEvent)
    .scalar_subquery()
)

__all__ = [
    "AnalysisOutcome",
    "AnalysisRun",
    "Base",
    "EventLevel",
    "EvidenceEvent",
    "EvidenceImport",
    "EvidenceRelation",
    "EvidenceSourceType",
    "Hypothesis",
    "HypothesisEvidence",
    "HypothesisStatus",
    "ImportFormat",
    "Incident",
    "IncidentStatus",
    "InvestigationReport",
    "ReportStatus",
    "Service",
    "Severity",
]
