"""Service adapters used by the project analysis flow."""

from dataclasses import dataclass
from typing import Any, Callable, Protocol

import httpx
from fastapi import HTTPException, status

from services.fl.app.schemas.fl import FileRiskInput, RiskAssessmentRequest
from services.fl.app.service import assess_project_risk
from services.ml.app.service import describe_model, predict_batch
from services.project.service import sca_client


@dataclass(slots=True)
class PredictionInput:
    file_path: str
    metrics: dict[str, Any]


@dataclass(slots=True)
class RiskInput:
    file_path: str
    defect_probability: float
    alert_severity: float
    security_severity: float


class PredictionService(Protocol):
    async def predict_batch(
        self,
        project_id: str | None,
        files: list[PredictionInput],
    ) -> dict[str, Any]: ...

    async def get_model_info(self) -> dict[str, Any]: ...


class RiskService(Protocol):
    async def assess(
        self,
        project_id: str | None,
        files: list[RiskInput],
    ) -> dict[str, Any]: ...


class StaticAnalysisService(Protocol):
    async def start_scan(
        self,
        repo_full_name: str,
        github_token: str | None = None,
        language: str | None = None,
        enable_llm: bool = True,
        llm_workers: int = 6,
        branch: str | None = None,
        commit_sha: str | None = None,
    ) -> dict[str, Any]: ...

    async def get_scan_status(self, scan_id: str) -> dict[str, Any]: ...


class InProcessPredictionAdapter(PredictionService):
    def __init__(self, bundle_getter: Callable[[], dict[str, Any] | None]):
        self._bundle_getter = bundle_getter

    async def predict_batch(
        self,
        project_id: str | None,
        files: list[PredictionInput],
    ) -> dict[str, Any]:
        bundle = self._bundle_getter()
        if bundle is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Ensemble bundle is not loaded. "
                    "Ensure model/v1.pkl exists and the service started correctly."
                ),
            )

        response = predict_batch(
            bundle=bundle,
            project_id=project_id,
            files=[
                {"file_path": file.file_path, "metrics": file.metrics}
                for file in files
            ],
        )
        return response.model_dump(mode="json")

    async def get_model_info(self) -> dict[str, Any]:
        return describe_model(self._bundle_getter()).model_dump(mode="json")


class InProcessRiskAdapter(RiskService):
    async def assess(
        self,
        project_id: str | None,
        files: list[RiskInput],
    ) -> dict[str, Any]:
        response = assess_project_risk(
            RiskAssessmentRequest(
                project_id=project_id,
                files=[
                    FileRiskInput(
                        file_path=file.file_path,
                        defect_probability=file.defect_probability,
                        alert_severity=file.alert_severity,
                        security_severity=file.security_severity,
                    )
                    for file in files
                ],
            )
        )
        return response.model_dump(mode="json")


class StaticAnalysisAdapter(StaticAnalysisService):
    def __init__(
        self,
        client_getter: Callable[[], httpx.AsyncClient],
        sca_base_url: str,
        api_prefix: str,
    ):
        self._client_getter = client_getter
        self._sca_base_url = sca_base_url
        self._api_prefix = api_prefix

    async def start_scan(
        self,
        repo_full_name: str,
        github_token: str | None = None,
        language: str | None = None,
        enable_llm: bool = True,
        llm_workers: int = 6,
        branch: str | None = None,
        commit_sha: str | None = None,
    ) -> dict[str, Any]:
        return await sca_client.start_scan(
            client=self._client_getter(),
            sca_base_url=self._sca_base_url,
            api_prefix=self._api_prefix,
            repo_full_name=repo_full_name,
            github_token=github_token,
            language=language,
            enable_llm=enable_llm,
            llm_workers=llm_workers,
            branch=branch,
            commit_sha=commit_sha,
        )

    async def get_scan_status(self, scan_id: str) -> dict[str, Any]:
        return await sca_client.get_scan_status(
            client=self._client_getter(),
            sca_base_url=self._sca_base_url,
            api_prefix=self._api_prefix,
            scan_id=scan_id,
        )
