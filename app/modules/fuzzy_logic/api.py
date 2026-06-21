"""Fuzzy risk API routes."""

from fastapi import APIRouter

from app.modules.fuzzy_logic.schemas import RiskAssessmentRequest, RiskAssessmentResponse
from app.modules.fuzzy_logic.service import assess_project_risk_async

router = APIRouter()


@router.post(
    "/assess",
    response_model=RiskAssessmentResponse,
    summary="Assess risk for a batch of files using fuzzy logic",
)
async def assess_risk(body: RiskAssessmentRequest) -> RiskAssessmentResponse:
    return await assess_project_risk_async(body)
