from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UTCDateTime, enum_column
from app.models.enums import IncidentStatus, Severity

if TYPE_CHECKING:
    from app.models.analysis import AnalysisRun
    from app.models.evidence import EvidenceEvent
    from app.models.evidence_import import EvidenceImport
    from app.models.hypothesis import Hypothesis
    from app.models.report import InvestigationReport
    from app.models.service import Service


class Incident(TimestampMixin, Base):
    __tablename__ = "incidents"
    __table_args__ = (
        CheckConstraint("length(trim(title)) > 0", name="title_not_blank"),
        CheckConstraint("length(trim(reference)) > 0", name="reference_not_blank"),
        CheckConstraint(
            "mitigated_at IS NULL OR mitigated_at >= detected_at", name="mitigated_after_detected"
        ),
        CheckConstraint(
            "resolved_at IS NULL OR resolved_at >= detected_at", name="resolved_after_detected"
        ),
        Index("ix_incidents_status_severity", "status", "severity"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Human-facing identifier such as "INC-0001"; assigned by the API in a later stage.
    reference: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text)
    severity: Mapped[Severity] = mapped_column(enum_column(Severity, "severity"), nullable=False)
    status: Mapped[IncidentStatus] = mapped_column(
        enum_column(IncidentStatus, "status"), nullable=False, default=IncidentStatus.OPEN
    )
    primary_service_id: Mapped[int | None] = mapped_column(
        ForeignKey("services.id", ondelete="SET NULL"), index=True
    )
    detected_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)
    mitigated_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    primary_service: Mapped["Service | None"] = relationship(back_populates="incidents")
    evidence_events: Mapped[list["EvidenceEvent"]] = relationship(
        back_populates="incident",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="EvidenceEvent.occurred_at",
    )
    hypotheses: Mapped[list["Hypothesis"]] = relationship(
        back_populates="incident", cascade="all, delete-orphan", passive_deletes=True
    )
    imports: Mapped[list["EvidenceImport"]] = relationship(
        back_populates="incident",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="EvidenceImport.id",
    )
    analysis_runs: Mapped[list["AnalysisRun"]] = relationship(
        back_populates="incident",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="AnalysisRun.id",
    )
    reports: Mapped[list["InvestigationReport"]] = relationship(
        back_populates="incident",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="InvestigationReport.version",
    )

    # ``evidence_count`` is attached as a column_property in app/models/__init__.py.

    @property
    def primary_service_name(self) -> str | None:
        return self.primary_service.name if self.primary_service else None
