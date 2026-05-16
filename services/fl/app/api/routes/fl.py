"""Fuzzy Logic risk assessment endpoints."""

import logging

from fastapi import APIRouter

from ...logic.engine import FuzzyRiskEngine
from ...logic.explainability import ExplanationGenerator
from ...schemas.fl import (
    FileRiskResult,
    OutlierInfo,
    ProjectRiskSummary,
    RiskAssessmentRequest,
    RiskAssessmentResponse,
)

logger = logging.getLogger("fl.routes")

router = APIRouter()


@router.post(
    "/assess",
    response_model=RiskAssessmentResponse,
    summary="Assess risk for a batch of files using fuzzy logic",
)
async def assess_risk(body: RiskAssessmentRequest) -> RiskAssessmentResponse:
    """Fuse per-file ML defect probabilities with SCA severity/security scores
    into interpretable risk levels for each file and for the project as a whole.

    Membership functions are built from the Five Number Summary of this
    request's data (adaptive mode) when at least 4 files are submitted.
    For smaller batches, fixed expert-chosen breakpoints are used instead.
    """
    # Build the engine from this request's data distribution
    file_values = [
        (
            f.defect_probability,
            f.alert_severity,
            f.security_severity,
        )
        for f in body.files
    ]
    engine = FuzzyRiskEngine(file_values)
    generator = ExplanationGenerator()

    file_results: list[dict] = []

    for f in body.files:
        result = engine.assess_file(
            defect_probability=f.defect_probability,
            alert_severity=f.alert_severity,
            security_severity=f.security_severity,
        )
        
        explanation_result = generator.generate(
            memberships=result["memberships"],
            risk_level=result["risk_level"],
            outlier_info=result.get("outlier_info", {}),
        )
        result["explanation"] = explanation_result["explanation"]
        result["key_factors"] = explanation_result["key_factors"]
        
        result["file_path"] = f.file_path
        result["defect_probability"] = f.defect_probability
        file_results.append(result)

    project_summary = engine.assess_project(file_results)

    return RiskAssessmentResponse(
        project_id=body.project_id,
        file_results=[
            FileRiskResult(
                **{k: v for k, v in r.items() if k != "outlier_info"},
                outlier_info=OutlierInfo(**r.get("outlier_info", {})),
            )
            for r in file_results
        ],
        project_summary=ProjectRiskSummary(**project_summary),
    )
