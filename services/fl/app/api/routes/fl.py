"""Fuzzy Logic risk assessment endpoints."""

import logging

from fastapi import APIRouter

from ...schemas.fl import RiskAssessmentRequest, RiskAssessmentResponse
from ...service import assess_project_risk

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
    return assess_project_risk(body)
