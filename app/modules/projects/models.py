import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, Enum, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class ProjectStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"


class Project(Base):
    __tablename__ = "projects"

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "repo_full_name",
            "branch",
            name="uq_project_user_repo_branch",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    repo_full_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        comment="owner/repo",
    )
    branch: Mapped[str] = mapped_column(String(255), nullable=False)
    last_commit_sha: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        comment="SHA of the latest commit at creation time (SHA-1=40, SHA-256=64 chars)",
    )
    status: Mapped[ProjectStatus] = mapped_column(
        Enum(ProjectStatus, name="project_status"),
        default=ProjectStatus.ACTIVE,
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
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

    user = relationship("User", back_populates="projects", lazy="selectin")
    file_metrics = relationship(
        "FileMetrics",
        back_populates="project",
        cascade="all, delete-orphan",
    )
    fuzzy_logic_analyses = relationship(
        "FuzzyLogicAnalysis",
        back_populates="project",
        cascade="all, delete-orphan",
    )
    defect_prediction_analyses = relationship(
        "DefectPredictionAnalysis",
        back_populates="project",
        cascade="all, delete-orphan",
    )
    scan_analyses = relationship(
        "ScanAnalysis",
        back_populates="project",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<Project id={self.id} name={self.name!r} repo={self.repo_full_name}>"
