from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.evidence import EvidenceEvent
    from app.models.incident import Incident


class Service(TimestampMixin, Base):
    """A system component that incidents and evidence can be attributed to."""

    __tablename__ = "services"
    __table_args__ = (
        CheckConstraint("length(trim(name)) > 0", name="name_not_blank"),
        CheckConstraint("tier BETWEEN 1 AND 4", name="tier_range"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    owner_team: Mapped[str | None] = mapped_column(String(100))
    # 1 = business critical ... 4 = internal / low impact
    tier: Mapped[int] = mapped_column(Integer, nullable=False, default=3)

    incidents: Mapped[list["Incident"]] = relationship(
        back_populates="primary_service", passive_deletes=True
    )
    evidence_events: Mapped[list["EvidenceEvent"]] = relationship(
        back_populates="service", passive_deletes=True
    )
