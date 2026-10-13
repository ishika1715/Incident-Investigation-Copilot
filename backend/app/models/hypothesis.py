from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, enum_column
from app.models.enums import EvidenceRelation, HypothesisStatus

if TYPE_CHECKING:
    from app.models.evidence import EvidenceEvent
    from app.models.incident import Incident


class Hypothesis(TimestampMixin, Base):
    """A candidate explanation for an incident, scored by the evidence linked to it."""

    __tablename__ = "hypotheses"
    __table_args__ = (
        CheckConstraint("length(trim(title)) > 0", name="title_not_blank"),
        CheckConstraint("confidence >= 0.0 AND confidence <= 1.0", name="confidence_range"),
        UniqueConstraint("incident_id", "title"),
        UniqueConstraint("id", "incident_id"),
        CheckConstraint("rank IS NULL OR rank >= 1", name="rank_positive"),
        CheckConstraint("score IS NULL OR (score >= 0 AND score <= 100)", name="score_range"),
        Index("ix_hypotheses_incident_id_status", "incident_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    incident_id: Mapped[int] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[HypothesisStatus] = mapped_column(
        enum_column(HypothesisStatus, "status"), nullable=False, default=HypothesisStatus.PROPOSED
    )
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    # Engine-generated hypotheses carry their rule, run, rank and score explanation;
    # these are NULL for hypotheses entered by people.
    analysis_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("analysis_runs.id", ondelete="SET NULL"), index=True
    )
    rule_id: Mapped[str | None] = mapped_column(String(64))
    rank: Mapped[int | None] = mapped_column(Integer)
    score: Mapped[int | None] = mapped_column(Integer)
    score_breakdown: Mapped[dict[str, Any] | None] = mapped_column(JSON)

    incident: Mapped["Incident"] = relationship(back_populates="hypotheses")
    evidence_links: Mapped[list["HypothesisEvidence"]] = relationship(
        back_populates="hypothesis",
        cascade="all, delete-orphan",
        passive_deletes=True,
        overlaps="evidence_event,hypothesis_links",
    )


class HypothesisEvidence(TimestampMixin, Base):
    """Association between a hypothesis and an evidence event of the *same* incident.

    ``incident_id`` participates in both composite foreign keys, so the database itself
    rejects a link between a hypothesis and evidence that belong to different incidents.
    """

    __tablename__ = "hypothesis_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["hypothesis_id", "incident_id"],
            ["hypotheses.id", "hypotheses.incident_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["evidence_event_id", "incident_id"],
            ["evidence_events.id", "evidence_events.incident_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("hypothesis_id", "evidence_event_id"),
        CheckConstraint("weight >= 0.0 AND weight <= 1.0", name="weight_range"),
        Index("ix_hypothesis_evidence_evidence_event_id", "evidence_event_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    incident_id: Mapped[int] = mapped_column(Integer, nullable=False)
    hypothesis_id: Mapped[int] = mapped_column(Integer, nullable=False)
    evidence_event_id: Mapped[int] = mapped_column(Integer, nullable=False)
    relation: Mapped[EvidenceRelation] = mapped_column(
        enum_column(EvidenceRelation, "relation"), nullable=False
    )
    weight: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    rationale: Mapped[str | None] = mapped_column(Text)

    hypothesis: Mapped["Hypothesis"] = relationship(
        back_populates="evidence_links", overlaps="evidence_event,hypothesis_links"
    )
    evidence_event: Mapped["EvidenceEvent"] = relationship(
        back_populates="hypothesis_links", overlaps="hypothesis,evidence_links"
    )
