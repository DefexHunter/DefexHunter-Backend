"""Application service for root-app static analysis scans."""

import uuid
from collections.abc import Callable

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import SessionLocal
from app.modules.auth import service as auth_service
from app.modules.auth.models import User
from app.modules.projects import service as project_service
from app.modules.scans import repository
from app.modules.scans.models import ScanAnalysis
from app.modules.scans.pipeline import cancel_scan, is_scan_active, launch_scan, wait_for_scan_task
from app.modules.scans.schemas import (
    LanguageInfo,
    LanguageListResponse,
    ScanCreatedResponse,
    ScanRequest,
    ScanStatusResponse,
)
from app.modules.static_analysis.languages import LANGUAGE_CONFIG

_READY_SCAN_STATUSES = {"risk_ready", "completed"}
_LLM_ANALYSIS_FIELDS = ("summary", "classification", "fix")


async def start_scan(
    *,
    db: AsyncSession,
    body: ScanRequest,
    github_token: str | None = None,
) -> ScanCreatedResponse:
    if body.language and body.language not in LANGUAGE_CONFIG:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Unsupported language '{body.language}'. "
                f"Supported: {list(LANGUAGE_CONFIG.keys())}"
            ),
        )
    if body.build_mode == "manual" and not body.build_command:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="build_command is required when build_mode is manual.",
        )

    reusable_scan = await repository.get_reusable_scan(
        db,
        source=body.source,
        source_type=body.source_type,
        language=body.language,
        enable_llm=body.enable_llm,
        branch=body.branch,
        commit_sha=body.commit_sha,
    )
    if reusable_scan:
        is_same_or_unassigned = reusable_scan.project_id == body.project_id or reusable_scan.project_id is None
        is_completed_or_ready = reusable_scan.status in _READY_SCAN_STATUSES
        is_active = is_scan_active(reusable_scan.id)
        has_required_llm_analysis = _has_required_llm_analysis(reusable_scan)

        if is_same_or_unassigned and ((is_completed_or_ready and has_required_llm_analysis) or is_active):
            if body.project_id and reusable_scan.project_id is None:
                reusable_scan.project_id = body.project_id
                await db.commit()

            message = (
                "Matching scan already exists for this commit."
                if is_completed_or_ready
                else "Matching scan already exists and is in progress."
            )
            return ScanCreatedResponse(
                scan_id=reusable_scan.id,
                status=reusable_scan.status,
                message=message,
            )

        elif is_completed_or_ready and has_required_llm_analysis:
            # Belongs to a different project -> Clone it
            cloned_scan = await repository.clone_scan(
                db,
                original_scan=reusable_scan,
                new_project_id=body.project_id,
            )
            return ScanCreatedResponse(
                scan_id=cloned_scan.id,
                status=cloned_scan.status,
                message="Scan results loaded from cache for this commit.",
            )

    scan = await repository.create_scan(
        db,
        source=body.source,
        source_type=body.source_type,
        language=body.language,
        enable_llm=body.enable_llm,
        branch=body.branch,
        commit_sha=body.commit_sha,
        project_id=body.project_id,
    )

    launch_scan(
        scan_id=scan.id,
        source=body.source,
        source_type=body.source_type,
        language=body.language,
        enable_llm=body.enable_llm,
        llm_workers=body.llm_workers,
        github_token=github_token,
        branch=body.branch,
        commit_sha=body.commit_sha,
        build_mode=body.build_mode,
        build_command=body.build_command,
    )

    return ScanCreatedResponse(
        scan_id=scan.id,
        status="queued",
        message="Scan started. Poll GET /scan/{scan_id} for progress.",
    )


async def start_project_scan(
    *,
    db: AsyncSession,
    body: ScanRequest,
    current_user: User,
    github_token: str | None = None,
) -> ScanCreatedResponse:
    project = await project_service.get_project(db, current_user, body.project_id)
    body.source = project.repo_full_name
    body.branch = project.branch
    body.commit_sha = project.last_commit_sha
    body.source_type = "github"

    return await start_scan(
        db=db,
        body=body,
        github_token=github_token or auth_service.get_optional_github_token(current_user),
    )


def _has_required_llm_analysis(scan: ScanAnalysis) -> bool:
    if not scan.enable_llm:
        return True
    if scan.total_issues == 0 or scan.issues == []:
        return True
    if not isinstance(scan.issues, list):
        return False

    return all(_issue_has_required_llm_analysis(issue) for issue in scan.issues)


def _issue_has_required_llm_analysis(issue: object) -> bool:
    if not isinstance(issue, dict):
        return False

    analysis = issue.get("llm_analysis")
    if not isinstance(analysis, dict):
        return False

    if not str(issue.get("code", "")).strip():
        return True

    return all(
        _is_successful_llm_field(analysis.get(field, ""))
        for field in _LLM_ANALYSIS_FIELDS
    )


def _is_successful_llm_field(value: object) -> bool:
    text = str(value).strip()
    return bool(text) and not text.startswith("[!]")


async def get_scan(*, db: AsyncSession, scan_id: uuid.UUID) -> ScanAnalysis | None:
    return await repository.get_scan(db, scan_id)


async def get_latest_scan_by_project(
    db: AsyncSession,
    project_id: uuid.UUID,
) -> ScanAnalysis | None:
    return await repository.get_latest_scan_by_project(db, project_id)


async def get_latest_scan_by_project_statuses(
    db: AsyncSession,
    project_id: uuid.UUID,
    statuses: set[str],
    *,
    commit_sha: str | None = None,
) -> ScanAnalysis | None:
    return await repository.get_latest_scan_by_project_statuses(
        db,
        project_id,
        statuses,
        commit_sha=commit_sha,
    )


async def delete_scan(
    *,
    db: AsyncSession,
    scan_id: uuid.UUID,
    scan_status: str,
) -> None:
    was_active = await cancel_scan(scan_id)
    if not was_active and scan_status not in {"completed", "failed"}:
        await repository.update_scan_failed(
            db,
            scan_id,
            error_message="Cancelled by user",
        )


def list_languages() -> LanguageListResponse:
    return LanguageListResponse(
        languages=[
            LanguageInfo(key=key, name=value["name"], extensions=value["extensions"])
            for key, value in LANGUAGE_CONFIG.items()
        ]
    )


class InProcessStaticAnalysisAdapter:
    """Project-flow adapter that calls the root scan service directly."""

    def __init__(
        self,
        session_factory: Callable[[], AsyncSession] = SessionLocal,
    ):
        self._session_factory = session_factory

    async def start_scan(
        self,
        repo_full_name: str,
        github_token: str | None = None,
        language: str | None = None,
        enable_llm: bool = True,
        llm_workers: int = 6,
        branch: str | None = None,
        commit_sha: str | None = None,
        build_mode: str = "auto",
        build_command: str | None = None,
        project_id: uuid.UUID = ...,
    ) -> dict:
        async with self._session_factory() as db:
            response = await start_scan(
                db=db,
                body=ScanRequest(
                    source=repo_full_name,
                    source_type="github",
                    language=language,
                    enable_llm=enable_llm,
                    llm_workers=llm_workers,
                    branch=branch,
                    commit_sha=commit_sha,
                    build_mode=build_mode,
                    build_command=build_command,
                    project_id=project_id,
                ),
                github_token=github_token,
            )
            return response.model_dump(mode="json")

    async def get_scan_status(self, scan_id: str) -> dict:
        async with self._session_factory() as db:
            scan = await get_scan(db=db, scan_id=uuid.UUID(scan_id))
            if scan is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Scan not found",
                )
            return ScanStatusResponse.model_validate(scan).model_dump(mode="json")


async def wait_for_scan(scan_id: uuid.UUID) -> None:
    await wait_for_scan_task(scan_id)
