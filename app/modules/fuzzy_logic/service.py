"""Fuzzy risk service logic."""

import asyncio
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from .engine import FuzzyRiskEngine
from .explanation import ExplanationGenerator
from . import repository
from .models import FuzzyLogicAnalysis
from .schemas import (
    FileRiskResult,
    OutlierInfo,
    ProjectRiskSummary,
    RiskAssessmentRequest,
    RiskAssessmentResponse,
)


def assess_project_risk(body: RiskAssessmentRequest) -> RiskAssessmentResponse:
    file_values = [
        (
            item.defect_probability,
            item.alert_severity,
            item.security_severity,
        )
        for item in body.files
    ]
    engine = FuzzyRiskEngine(file_values)
    generator = ExplanationGenerator()

    file_results: list[dict] = []
    for item in body.files:
        result = engine.assess_file(
            defect_probability=item.defect_probability,
            alert_severity=item.alert_severity,
            security_severity=item.security_severity,
        )
        explanation_result = generator.generate(
            memberships=result["memberships"],
            risk_level=result["risk_level"],
            outlier_info=result.get("outlier_info", {}),
        )
        result["explanation"] = explanation_result["explanation"]
        result["key_factors"] = explanation_result["key_factors"]
        result["file_path"] = item.file_path
        result["defect_probability"] = item.defect_probability
        file_results.append(result)

    project_summary = engine.assess_project(file_results)

    return RiskAssessmentResponse(
        project_id=body.project_id,
        file_results=[
            FileRiskResult(
                **{k: v for k, v in result.items() if k != "outlier_info"},
                outlier_info=OutlierInfo(**result.get("outlier_info", {})),
            )
            for result in file_results
        ],
        project_summary=ProjectRiskSummary(**project_summary),
    )


async def assess_project_risk_async(
    body: RiskAssessmentRequest,
) -> RiskAssessmentResponse:
    return await asyncio.to_thread(assess_project_risk, body)


def scan_cache_key(scan_id: str | None) -> str:
    return repository.scan_cache_key(scan_id)


async def get_for_project_snapshot(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    commit_sha: str,
    scan_id: str | None,
) -> FuzzyLogicAnalysis | None:
    return await repository.get_for_project_snapshot(
        db,
        project_id=project_id,
        commit_sha=commit_sha,
        scan_id=scan_id,
    )


async def get_latest_for_project(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    commit_sha: str,
    scan_id: str | None = None,
) -> FuzzyLogicAnalysis | None:
    return await repository.get_latest_for_project(
        db,
        project_id=project_id,
        commit_sha=commit_sha,
        scan_id=scan_id,
    )


async def get_latest_any_for_project(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
) -> FuzzyLogicAnalysis | None:
    return await repository.get_latest_any_for_project(db, project_id=project_id)


async def upsert_for_project_snapshot(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    commit_sha: str,
    scan_id: str | None,
    file_count: int,
    result_json: dict,
) -> FuzzyLogicAnalysis:
    return await repository.upsert_for_project_snapshot(
        db,
        project_id=project_id,
        commit_sha=commit_sha,
        scan_id=scan_id,
        file_count=file_count,
        result_json=result_json,
    )
