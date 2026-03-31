"""Pydantic schemas for file-level metrics endpoints."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, model_validator

from services.project.models.file_metrics import ExtractionStatus


class FileMetricsRead(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    file_path: str
    commit_sha: str
    metrics_json: dict[str, Any] | None
    function_metrics: list[dict[str, Any]] | None
    status: ExtractionStatus
    error_message: str | None
    created_at: datetime

    @model_validator(mode="after")
    def strip_nested_file_path(self):
        if isinstance(self.metrics_json, dict) and "file_path" in self.metrics_json:
            self.metrics_json = {
                key: value for key, value in self.metrics_json.items() if key != "file_path"
            }
        return self

    model_config = {"from_attributes": True}


class ExtractionStatusRead(BaseModel):
    project_id: uuid.UUID
    total: int
    completed: int
    failed: int
    pending: int

