"""Pydantic schemas for requirements analysis."""

from typing import List, Literal, Optional
from pydantic import BaseModel, Field


class Requirement(BaseModel):
    id: str = Field(..., description="Unique ID (e.g., REQ-001)")
    description: str = Field(..., description="The full text of the requirement")
    type: Literal["Functional", "Non-Functional", "User Story", "Bug Report"]
    priority: Literal["High", "Medium", "Low"] = "Medium"
    acceptance_criteria: List[str] = Field(
        default_factory=list,
        description="List of conditions to be met"
    )
    potential_defects: List[str] = Field(
        default_factory=list,
        description="Ambiguities or logical errors found in this requirement"
    )


class ExtractionResponse(BaseModel):
    file_name: str
    project_name: Optional[str] = "Detected Project Name"
    requirements: List[Requirement]


class AnalysisStatus(BaseModel):
    status: Literal["queued", "processing", "completed", "failed"]
    progress: Optional[str] = None
    error: Optional[str] = None
    result: Optional[ExtractionResponse] = None