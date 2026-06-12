"""Schemas for combined reports."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ReportSection(BaseModel):
    status: str
    summary: dict[str, Any] = Field(default_factory=dict)
    items: list[dict[str, Any]] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class ReportTable(BaseModel):
    title: str
    columns: list[str]
    rows: list[dict[str, Any]] = Field(default_factory=list)


class ReportChapter(BaseModel):
    number: int
    title: str
    summary: str = ""
    bullets: list[str] = Field(default_factory=list)
    tables: list[ReportTable] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class CombinedReport(BaseModel):
    """Combined 4-chapter report covering Defect Prediction, SCA, and Fuzzy Logic."""

    project: dict[str, Any]
    generated_at: datetime
    chapters: list[ReportChapter]
    insights: dict[str, list[str]] = Field(default_factory=dict)
    recommendations: dict[str, list[str]] = Field(default_factory=dict)
