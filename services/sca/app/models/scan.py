"""ScanAnalysis ORM model."""

import uuid

from sqlalchemy import Column, String, Boolean, Integer, Text, DateTime, JSON
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func

from ..db.session import Base


class ScanAnalysis(Base):
    __tablename__ = "scan_analyses"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), nullable=True)
    project_id = Column(UUID(as_uuid=True), nullable=True)

    source = Column(String, nullable=False)
    source_type = Column(String, nullable=False, default="auto")
    language = Column(String, nullable=True)
    enable_llm = Column(Boolean, nullable=False, default=True)
    branch = Column(String, nullable=True)
    commit_sha = Column(String, nullable=True)

    status = Column(String, nullable=False, default="queued")
    progress = Column(String, nullable=True)

    total_issues = Column(Integer, nullable=True)
    statistics = Column(JSON, nullable=True)
    fuzzy_inputs = Column(JSON, nullable=True)
    issues = Column(JSON, nullable=True)
    cache_metadata = Column(JSON, nullable=True)
    error_message = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    started_at = Column(DateTime(timezone=True), nullable=True)
    risk_ready_at = Column(DateTime(timezone=True), nullable=True)
    llm_completed_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)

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
