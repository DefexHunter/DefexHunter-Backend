"""FileMetrics model — stores per-file JM1 metrics for a project."""

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import String, DateTime, ForeignKey, Enum, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class ExtractionStatus(str, enum.Enum):
    PENDING = "PENDING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class FileMetrics(Base):
    __tablename__ = "file_metrics"

    __table_args__ = (
        UniqueConstraint(
            "project_id", "file_path", "commit_sha",
            name="uq_file_metrics_project_file_commit",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    file_path: Mapped[str] = mapped_column(
        String(1024), nullable=False,
        comment="Relative path from repo root",
    )
    commit_sha: Mapped[str] = mapped_column(
        String(64), nullable=False,
        comment="Commit SHA this extraction is based on (SHA-1=40, SHA-256=64 chars)",
    )

    # File-level aggregated JM1 metrics (21 fields):
    #   LOC_BLANK, BRANCH_COUNT, LOC_CODE_AND_COMMENT, LOC_COMMENTS,
    #   CYCLOMATIC_COMPLEXITY, DESIGN_COMPLEXITY, ESSENTIAL_COMPLEXITY,
    #   LOC_EXECUTABLE, HALSTEAD_*, NUM_*, LOC_TOTAL, num_functions, avg_*
    metrics_json: Mapped[dict] = mapped_column(
        JSONB, nullable=True,
        comment="Aggregated file-level JM1 metrics dict",
    )

    # Per-function breakdown (list of dicts, one per function in this file)
    function_metrics: Mapped[list] = mapped_column(
        JSONB, nullable=True,
        comment="List of per-function JM1 metric dicts",
    )

    status: Mapped[ExtractionStatus] = mapped_column(
        Enum(ExtractionStatus, name="extraction_status"),
        default=ExtractionStatus.PENDING,
        nullable=False,
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationship back to project
    project = relationship("Project", back_populates="file_metrics")

    def __repr__(self) -> str:
        return f"<FileMetrics project={self.project_id} file={self.file_path!r} status={self.status}>"

