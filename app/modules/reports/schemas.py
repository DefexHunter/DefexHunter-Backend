"""Schemas for project reports."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ReportSection(BaseModel):
    status: str
    summary: dict[str, Any] = Field(default_factory=dict)
    items: list[dict[str, Any]] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class ProjectReport(BaseModel):
    project: dict[str, Any]
    generated_at: datetime
    executive_summary: dict[str, Any]
    sections: dict[str, ReportSection]
