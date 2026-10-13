from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, enum_column
from app.models.enums import AnalysisOutcome

if TYPE_CHECKING:
    from app.models.incident import Incident


class AnalysisRun(TimestampMixin, Base):
    """One execution of the deterministic investigation engine over an incident's evidence.

    ``(incident_id, engine_version, evidence_digest)`` is unique: re-analysing unchanged evidence
    with the same engine returns the stored run instead of producing a new one.
    """

    __tablename__ = "analysis_runs"
    __table_args__ = (
        UniqueConstraint("incident_id", "engine_version", "evidence_digest"),
        CheckConstraint("event_count >= 0", name="event_count_non_negative"),
        CheckConstraint("length(evidence_digest) = 64", name="evidence_digest_sha256"),
        CheckConstraint("length(result_digest) = 64", name="result_digest_sha256"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    incident_id: Mapped[int] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    engine_version: Mapped[str] = mapped_column(String(32), nullable=False)
    evidence_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    event_count: Mapped[int] = mapped_column(Integer, nullable=False)
    outcome: Mapped[AnalysisOutcome] = mapped_column(enum_column(AnalysisOutcome, "outcome"), nullable=False)
    # Full structured engine output (observations, correlations, hypotheses, report data).
    result: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    result_digest: Mapped[str] = mapped_column(String(64), nullable=False)

    incident: Mapped["Incident"] = relationship(back_populates="analysis_runs")
