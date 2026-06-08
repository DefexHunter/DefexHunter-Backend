import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field
from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class DiagramFormat(str, Enum):
    PLANTUML = "plantuml"
    MERMAID = "mermaid"
    XMI = "xmi"


class DiagramType(str, Enum):
    CLASS = "class"
    SEQUENCE = "sequence"
    ACTIVITY = "activity"
    USECASE = "usecase"


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ValidationRequest(BaseModel):
    diagram_content: str = Field(..., description="Diagram content")
    diagram_name: str = Field(..., description="Name of the diagram file")
    diagram_type: DiagramType = Field(..., description="Type of diagram")
    format: DiagramFormat = Field(default=DiagramFormat.PLANTUML, description="Diagram format")


class ViolationResponse(BaseModel):
    id: int
    severity: str
    category: str
    element: str
    description: str
    suggestion: Optional[str] = None


class ValidationSummary(BaseModel):
    total_violations: int
    high: int
    medium: int
    low: int
    defect_score: float
    risk_level: RiskLevel
    risk_score: float
    confidence: float


class MetricsResponse(BaseModel):
    total_classes: Optional[int] = 0
    total_relationships: Optional[int] = 0
    total_attributes: Optional[int] = 0
    total_methods: Optional[int] = 0
    avg_methods_per_class: Optional[float] = 0.0
    complexity_score: float
    total_nodes: Optional[int] = 0
    total_actions: Optional[int] = 0
    total_decisions: Optional[int] = 0
    total_forks: Optional[int] = 0
    total_joins: Optional[int] = 0
    cyclomatic_complexity: Optional[int] = 0
    total_actors: Optional[int] = 0
    total_use_cases: Optional[int] = 0


class ValidationResponse(BaseModel):
    validation_id: str
    diagram_name: str
    diagram_type: DiagramType
    timestamp: datetime
    summary: ValidationSummary
    violations: list[ViolationResponse]
    metrics: MetricsResponse


class DiagramAnalysis(Base):
    __tablename__ = "diagram_analyses"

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
    commit_sha: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    diagram_name: Mapped[str] = mapped_column(String(255), nullable=False)
    artifact_key: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    diagram_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    format: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    result_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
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
