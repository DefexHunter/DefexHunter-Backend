"""Pydantic schemas for requirements analysis."""

from typing import Annotated, List, Literal, Optional, Union
from pydantic import BaseModel, Field


class SegmentedRequirement(BaseModel):
    id: str = Field(..., description="Simple requirement ID (e.g., REQ-001)")
    text: str = Field(..., description="Raw requirement text as written in the document")


class SegmentationResponse(BaseModel):
    file_name: str
    requirements: List[SegmentedRequirement]


class RequirementIssue(BaseModel):
    type: Literal["Ambiguity", "Incompleteness"]
    requirement_id: str
    flagged_phrase: str
    reason: str


class InconsistencyIssue(BaseModel):
    type: Literal["Inconsistency"]
    requirement_id_a: str
    phrase_a: str
    requirement_id_b: str
    phrase_b: str
    reason: str


Issue = Annotated[
    Union[RequirementIssue, InconsistencyIssue],
    Field(discriminator="type"),
]


class ItemIssueReport(BaseModel):
    requirements: List[SegmentedRequirement]
    issues: List[RequirementIssue]


class InconsistencyReport(BaseModel):
    issues: List[InconsistencyIssue]


class AnalysisReport(BaseModel):
    file_name: str
    requirements: List[SegmentedRequirement]
    issues: List[Issue]


class AnalysisRequest(BaseModel):
    file_name: Optional[str] = "requirements"
    requirements: List[SegmentedRequirement]


class AnalysisStatus(BaseModel):
    status: Literal["queued", "processing", "completed", "failed"]
    progress: Optional[str] = None
    error: Optional[str] = None
    result: Optional[AnalysisReport] = None
