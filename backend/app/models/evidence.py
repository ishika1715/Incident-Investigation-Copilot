from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UTCDateTime, enum_column
from app.models.enums import EventLevel, EvidenceSourceType

if TYPE_CHECKING:
    from app.models.evidence_import import EvidenceImport
    from app.models.hypothesis import HypothesisEvidence
    from app.models.incident import Incident
    from app.models.service import Service


class EvidenceEvent(TimestampMixin, Base):
    """A timestamped observation (log line, alert, deploy, metric breach...) attached to an incident."""

    __tablename__ = "evidence_events"
    __table_args__ = (
        CheckConstraint("length(trim(message)) > 0", name="message_not_blank"),
        CheckConstraint("source_record IS NULL OR source_record >= 1", name="source_record_positive"),
        CheckConstraint("length(fingerprint) = 64", name="fingerprint_sha256"),
        # Composite key target so hypothesis links can prove they stay within one incident.
        UniqueConstraint("id", "incident_id"),
        # Duplicate-ingestion policy: one event per fingerprint per incident (see docs/ingestion.md).
        UniqueConstraint("incident_id", "fingerprint"),
        Index("ix_evidence_events_incident_id_occurred_at", "incident_id", "occurred_at"),
        Index("ix_evidence_events_service_id_occurred_at", "service_id", "occurred_at"),
        Index("ix_evidence_events_correlation_id", "correlation_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    incident_id: Mapped[int] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False
    )
    service_id: Mapped[int | None] = mapped_column(ForeignKey("services.id", ondelete="SET NULL"))
    source_type: Mapped[EvidenceSourceType] = mapped_column(
        enum_column(EvidenceSourceType, "source_type"), nullable=False
    )
    level: Mapped[EventLevel] = mapped_column(
        enum_column(EventLevel, "level"), nullable=False, default=EventLevel.INFO
    )
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    # Request/trace identifier that ties events across services together.
    correlation_id: Mapped[str | None] = mapped_column(String(128))
    # The source system's own id for this record (input field ``event_id``), e.g. an alert id.
    external_id: Mapped[str | None] = mapped_column(String(255))
    attributes: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)

    # Provenance: which upload produced the event, where in the file, and the raw values
    # before normalisation.
    import_id: Mapped[int | None] = mapped_column(
        ForeignKey("evidence_imports.id", ondelete="SET NULL"), index=True
    )
    source_record: Mapped[int | None] = mapped_column(Integer)
    original_timestamp: Mapped[str | None] = mapped_column(String(64))
    original_severity: Mapped[str | None] = mapped_column(String(32))
    original_event_type: Mapped[str | None] = mapped_column(String(64))

    incident: Mapped["Incident"] = relationship(back_populates="evidence_events")
    service: Mapped["Service | None"] = relationship(back_populates="evidence_events")
    evidence_import: Mapped["EvidenceImport | None"] = relationship(back_populates="events")
    hypothesis_links: Mapped[list["HypothesisEvidence"]] = relationship(
        back_populates="evidence_event",
        cascade="all, delete-orphan",
        passive_deletes=True,
        overlaps="hypothesis,evidence_links",
    )

    @property
    def service_name(self) -> str | None:
        return self.service.name if self.service else None

    @property
    def provenance(self) -> dict[str, Any]:
        return {
            "import_id": self.import_id,
            "filename": self.evidence_import.filename if self.evidence_import else None,
            "record": self.source_record,
            "original_timestamp": self.original_timestamp,
            "original_severity": self.original_severity,
            "original_event_type": self.original_event_type,
        }
