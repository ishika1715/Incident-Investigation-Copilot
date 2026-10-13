from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, enum_column
from app.models.enums import ImportFormat

if TYPE_CHECKING:
    from app.models.evidence import EvidenceEvent
    from app.models.incident import Incident


class EvidenceImport(TimestampMixin, Base):
    """One uploaded evidence file: the provenance record shared by every event it produced."""

    __tablename__ = "evidence_imports"
    __table_args__ = (
        CheckConstraint("length(trim(filename)) > 0", name="filename_not_blank"),
        CheckConstraint("size_bytes >= 0", name="size_non_negative"),
        CheckConstraint(
            "total_records >= 0 AND imported_count >= 0 AND duplicate_count >= 0",
            name="counts_non_negative",
        ),
        CheckConstraint(
            "imported_count + duplicate_count = total_records", name="counts_add_up"
        ),
        Index("ix_evidence_imports_incident_id_content_sha256", "incident_id", "content_sha256"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    incident_id: Mapped[int] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_format: Mapped[ImportFormat] = mapped_column(
        enum_column(ImportFormat, "file_format"), nullable=False
    )
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    # IANA zone used for timestamps without an offset, if the uploader supplied one.
    timezone_hint: Mapped[str | None] = mapped_column(String(64))
    total_records: Mapped[int] = mapped_column(Integer, nullable=False)
    imported_count: Mapped[int] = mapped_column(Integer, nullable=False)
    duplicate_count: Mapped[int] = mapped_column(Integer, nullable=False)

    incident: Mapped["Incident"] = relationship(back_populates="imports")
    events: Mapped[list["EvidenceEvent"]] = relationship(back_populates="evidence_import")
