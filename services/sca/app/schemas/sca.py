"""Pydantic schemas for the SCA endpoint."""

import uuid
from datetime import datetime
from typing import Optional, List, Literal, Any

from pydantic import BaseModel, Field

from ..core.config import settings


class ScanRequest(BaseModel):
    source: str = Field(..., description="GitHub URL, local path, or ZIP file path")
    source_type: Literal["auto", "github", "local", "zip"] = "auto"
    language: Optional[str] = Field(None, description="Programming language (null = auto-detect)")
    enable_llm: bool = True
    llm_workers: int = Field(default=settings.LLM_MAX_WORKERS, ge=1, le=50)
    branch: Optional[str] = Field(None, description="Repository branch for cache fingerprinting")
    commit_sha: Optional[str] = Field(None, description="Repository commit SHA for cache fingerprinting")



class ScanCreatedResponse(BaseModel):
    scan_id: uuid.UUID
    status: str
    message: str


class IssueDetail(BaseModel):
    rule_id: Optional[str] = None
    file: str
    category: str
    severity: str
    message: str
    tags: List[str] = []
    security_severity: Optional[str] = None
    occurrences: int
    code: str = ""
    llm_analysis: Optional[dict] = None


class ScanStatusResponse(BaseModel):
    scan_id: uuid.UUID = Field(validation_alias="id")
    status: str
    progress: Optional[str] = None
    language: Optional[str] = None
    total_issues: Optional[int] = None
    statistics: Optional[dict[str, Any]] = None
    fuzzy_inputs: Optional[dict[str, Any]] = None
    issues: Optional[List[IssueDetail]] = None
    error_message: Optional[str] = None
    branch: Optional[str] = None
    commit_sha: Optional[str] = None
    risk_ready_at: Optional[datetime] = None
    llm_completed_at: Optional[datetime] = None
    cache_hit: Optional[bool] = None
    db_source: Optional[str] = None
    timings: Optional[dict[str, Any]] = None
    llm_status: Optional[str] = None
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class LanguageInfo(BaseModel):
    key: str
    name: str
    extensions: List[str]


class LanguageListResponse(BaseModel):
    languages: List[LanguageInfo]
