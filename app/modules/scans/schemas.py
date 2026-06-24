"""Pydantic schemas for root-app SCA endpoints."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.config import settings


class ScanRequest(BaseModel):
    source: str | None = Field(None, description="GitHub URL, local path, or ZIP file path")
    source_type: Literal["auto", "github", "local", "zip"] = "auto"
    language: str | None = Field(
        None,
        description="Programming language (null = auto-detect)",
    )
    build_mode: Literal["auto", "none", "autobuild", "manual"] = Field(
        "auto",
        description="CodeQL build strategy. Use manual with build_command for compiled projects.",
    )
    build_command: str | None = Field(
        None,
        description="Build command used when build_mode is manual.",
    )
    enable_llm: bool = True
    llm_workers: int = Field(default=settings.LLM_MAX_WORKERS, ge=1, le=50)
    branch: str | None = Field(
        None,
        description="Repository branch for cache fingerprinting",
    )
    commit_sha: str | None = Field(
        None,
        description="Repository commit SHA for cache fingerprinting",
    )
    project_id: uuid.UUID = Field(..., description="Owning project id")


class ScanCreatedResponse(BaseModel):
    scan_id: uuid.UUID
    status: str
    message: str


class IssueDetail(BaseModel):
    rule_id: str | None = None
    file: str
    category: str
    severity: str
    message: str
    tags: list[str] = []
    security_severity: str | None = None
    occurrences: int
    code: str = ""
    llm_analysis: dict | None = None


class ScanStatusResponse(BaseModel):
    scan_id: uuid.UUID = Field(validation_alias="id")
    project_id: uuid.UUID | None = None
    status: str
    progress: str | None = None
    language: str | None = None
    total_issues: int | None = None
    statistics: dict[str, Any] | None = None
    fuzzy_inputs: dict[str, Any] | None = None
    issues: list[IssueDetail] | None = None
    error_message: str | None = None
    error_details: dict[str, Any] | None = None
    branch: str | None = None
    commit_sha: str | None = None
    risk_ready_at: datetime | None = None
    llm_completed_at: datetime | None = None
    cache_hit: bool | None = None
    db_source: str | None = None
    timings: dict[str, Any] | None = None
    llm_status: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None

    model_config = {"from_attributes": True}


class LanguageInfo(BaseModel):
    key: str
    name: str
    extensions: list[str]


class LanguageListResponse(BaseModel):
    languages: list[LanguageInfo]
