"""Root-app ORM model for scan analyses."""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.db.session import Base


class ScanAnalysis(Base):
    __tablename__ = "scan_analyses"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    source: Mapped[str] = mapped_column(String, nullable=False)
    source_type: Mapped[str] = mapped_column(String, nullable=False, default="auto")
    language: Mapped[str | None] = mapped_column(String, nullable=True)
    enable_llm: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    branch: Mapped[str | None] = mapped_column(String, nullable=True)
    commit_sha: Mapped[str | None] = mapped_column(String, nullable=True)

    status: Mapped[str] = mapped_column(String, nullable=False, default="queued")
    progress: Mapped[str | None] = mapped_column(String, nullable=True)

    total_issues: Mapped[int | None] = mapped_column(Integer, nullable=True)
    statistics: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    fuzzy_inputs: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    issues: Mapped[list | None] = mapped_column(JSON, nullable=True)
    cache_metadata: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_details: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    risk_ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    llm_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    project = relationship("Project", back_populates="scan_analyses")

    @property
    def cache_hit(self) -> bool | None:
        return _metadata_value(self.cache_metadata, "cache_hit")

    @property
    def db_source(self) -> str | None:
        return _metadata_value(self.cache_metadata, "db_source")

    @property
    def timings(self) -> dict | None:
        return _metadata_value(self.cache_metadata, "timings")

    @property
    def llm_status(self) -> str | None:
        return _metadata_value(self.cache_metadata, "llm_status")


def _metadata_value(metadata: dict | None, key: str):
    if not isinstance(metadata, dict):
        return None
    return metadata.get(key)
