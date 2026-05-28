import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class FuzzyLogicAnalysis(Base):
    __tablename__ = "fuzzy_logic_analysis"

    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "commit_sha",
            "scan_cache_key",
            name="uq_fuzzy_logic_analysis_project_commit_scan",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    commit_sha: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        comment="Project commit SHA this FL result was calculated from",
    )
    scan_id: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        comment="SCA scan UUID used for enrichment, if any",
    )
    scan_cache_key: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        comment="Stable key for scan_id, including no-scan assessments",
    )
    file_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    result_json: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
        comment="Serialized ProjectRiskAssessmentResponse",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    project = relationship("Project", back_populates="fuzzy_logic_analyses")
