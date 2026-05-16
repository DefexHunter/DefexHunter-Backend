"""Fuzzy risk service logic."""

from services.fl.app.logic.engine import FuzzyRiskEngine
from services.fl.app.logic.explainability import ExplanationGenerator
from services.fl.app.schemas.fl import (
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
