"""Project routes — CRUD + GitHub repo/branch listing.

All endpoints require a valid Bearer access token.
"""

import uuid

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_db, get_current_user
from services.auth.models.user import User
from services.project.models.file_metrics import ExtractionStatus
from services.project.schemas.project import (
    GitHubBranchRead,
    GitHubRepoRead,
    ProjectCreate,
    ProjectRead,
)
from services.project.schemas.insights import (
    ActivityFeed,
    CommitActivity,
    IssuePrStats,
    LanguageDistribution,
    RepositoryInsights,
    RepositorySummary,
    TopContributors,
)
from services.project.schemas.metrics import ExtractionStatusRead, FileMetricsRead
from services.project.schemas.prediction import ProjectPredictionResponse
from services.project.schemas.risk import (
    AnalyzeStartedResponse,
    ProjectRiskAssessmentResponse,
)
from services.project.service import project_service
from services.project.service import metrics_extractor
from services.project.service import ml_client
from services.project.service import sca_client
from services.project.service import fl_client
from services.project.repository import metrics_repository

router = APIRouter()


# ──────────────────── GitHub helpers ─────────────────────────────


@router.get(
    "/github/repos",
    response_model=list[GitHubRepoRead],
    summary="List GitHub repos accessible to the authenticated user",
)
async def list_repos(
    current_user: User = Depends(get_current_user),
):
    """Uses the user's stored (encrypted) GitHub token to list repos."""
    return await project_service.list_github_repos(current_user)


@router.get(
    "/github/repos/{owner}/{repo}/branches",
    response_model=list[GitHubBranchRead],
    summary="List branches for a GitHub repo",
)
async def list_branches(
    owner: str,
    repo: str,
    current_user: User = Depends(get_current_user),
):
    return await project_service.list_github_branches(current_user, owner, repo)


# ──────────────────── Project CRUD ───────────────────────────────


@router.post(
    "",
    response_model=ProjectRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new project linked to a GitHub repo + branch",
)
async def create_project(
    data: ProjectCreate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Validates the repo/branch via GitHub API, fetches the latest commit SHA,
    then creates the project record and triggers background metrics extraction."""

    # Capture the encrypted token BEFORE create_project() calls db.commit().
    # SQLAlchemy's default expire_on_commit=True expires all ORM attributes
    # after commit, making lazy reloads unreliable for background tasks.
    token_encrypted = current_user.github_token_encrypted

    project = await project_service.create_project(db, current_user, data)

    background_tasks.add_task(
        metrics_extractor.run_extraction,
        project.id,
        project.repo_full_name,
        project.branch,
        project.last_commit_sha,
        token_encrypted,
    )

    return project


@router.get(
    "",
    response_model=list[ProjectRead],
    summary="List all projects for the current user",
)
async def list_projects(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await project_service.list_projects(db, current_user)


@router.get(
    "/{project_id}",
    response_model=ProjectRead,
    summary="Get a specific project by ID",
)
async def get_project(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await project_service.get_project(db, current_user, project_id)


@router.get(
    "/{project_id}/insights",
    response_model=RepositoryInsights,
    summary="Get full repository insights dashboard data",
)
async def get_repository_insights(
    project_id: uuid.UUID,
    days: int = 30,
    contributor_limit: int = 3,
    feed_limit: int = 3,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await project_service.get_project_insights(
        db,
        current_user,
        project_id,
        days=max(1, min(days, 90)),
        contributor_limit=max(1, min(contributor_limit, 10)),
        feed_limit=max(1, min(feed_limit, 10)),
    )


@router.get(
    "/{project_id}/insights/summary",
    response_model=RepositorySummary,
    summary="Get repository summary card metrics",
)
async def get_repository_summary(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    insights = await project_service.get_project_insights(db, current_user, project_id)
    return insights.summary


@router.get(
    "/{project_id}/insights/languages",
    response_model=LanguageDistribution,
    summary="Get repository language distribution",
)
async def get_repository_languages(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    insights = await project_service.get_project_insights(db, current_user, project_id)
    return insights.languages


@router.get(
    "/{project_id}/insights/activity",
    response_model=CommitActivity,
    summary="Get repository commit activity",
)
async def get_repository_activity(
    project_id: uuid.UUID,
    days: int = 30,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    insights = await project_service.get_project_insights(
        db,
        current_user,
        project_id,
        days=max(1, min(days, 90)),
    )
    return insights.activity


@router.get(
    "/{project_id}/insights/contributors",
    response_model=TopContributors,
    summary="Get top contributors",
)
async def get_repository_contributors(
    project_id: uuid.UUID,
    limit: int = 3,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    insights = await project_service.get_project_insights(
        db,
        current_user,
        project_id,
        contributor_limit=max(1, min(limit, 10)),
    )
    return insights.top_contributors


@router.get(
    "/{project_id}/insights/issues-prs",
    response_model=IssuePrStats,
    summary="Get open issues and pull-request stats",
)
async def get_repository_issue_pr_stats(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    insights = await project_service.get_project_insights(db, current_user, project_id)
    return insights.issues_prs


@router.get(
    "/{project_id}/insights/feed",
    response_model=ActivityFeed,
    summary="Get last repository activity events",
)
async def get_repository_feed(
    project_id: uuid.UUID,
    limit: int = 3,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    insights = await project_service.get_project_insights(
        db,
        current_user,
        project_id,
        feed_limit=max(1, min(limit, 10)),
    )
    return insights.feed


@router.delete(
    "/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a project",
)
async def delete_project(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await project_service.delete_project(db, current_user, project_id)


# ──────────────────── Metrics endpoints ──────────────────────────


@router.get(
    "/{project_id}/metrics",
    response_model=list[FileMetricsRead],
    summary="Get per-file JM1 metrics for a project",
)
async def get_project_metrics(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Returns stored file-level JM1 metrics. Empty list if extraction hasn't completed."""
    await project_service.get_project(db, current_user, project_id)
    return await metrics_repository.get_by_project(db, project_id)


@router.get(
    "/{project_id}/metrics/status",
    response_model=ExtractionStatusRead,
    summary="Get metrics extraction status for a project",
)
async def get_metrics_status(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Returns total/completed/failed/pending counts for the extraction."""
    await project_service.get_project(db, current_user, project_id)
    counts = await metrics_repository.get_status_counts(db, project_id)
    return ExtractionStatusRead(
        project_id=project_id,
        total=counts["total"],
        completed=counts["COMPLETED"],
        failed=counts["FAILED"],
        pending=counts["PENDING"],
    )


@router.post(
    "/{project_id}/metrics/extract",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Manually trigger (re-)extraction of JM1 metrics",
)
async def trigger_extraction(
    project_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Deletes existing metrics rows and re-runs extraction in the background."""
    project = await project_service.get_project(db, current_user, project_id)

    # Capture token before commit expires ORM attributes.
    token_encrypted = current_user.github_token_encrypted

    await metrics_repository.delete_by_project(db, project_id)
    await db.commit()

    background_tasks.add_task(
        metrics_extractor.run_extraction,
        project.id,
        project.repo_full_name,
        project.branch,
        project.last_commit_sha,
        token_encrypted,
    )

    return {"message": "Metrics extraction started.", "project_id": str(project_id)}


# ──────────────────── ML prediction endpoint ─────────────────────


@router.post(
    "/{project_id}/predict",
    response_model=ProjectPredictionResponse,
    summary="Run defect prediction for a project using the ML service",
)
async def predict_defects(
    project_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Fetch this project's completed JM1 metrics from the DB and forward them
    to the ML service to get per-file defect probabilities.

    Returns 409 if metrics extraction is still in progress, or 404 if no
    metrics have been stored yet (project may still be initialising).
    """
    await project_service.get_project(db, current_user, project_id)

    counts = await metrics_repository.get_status_counts(db, project_id)

    if counts["total"] == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "No metrics found for this project. "
                "Metrics are extracted automatically when a project is created; "
                "please wait a moment and try again."
            ),
        )

    if counts["PENDING"] > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Metrics extraction is still in progress "
                f"({counts['COMPLETED']}/{counts['total']} files completed). "
                "Please try again shortly."
            ),
        )

    all_rows = await metrics_repository.get_by_project(db, project_id)
    completed_rows = [
        r for r in all_rows if r.status == ExtractionStatus.COMPLETED and r.metrics_json
    ]

    if not completed_rows:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Metrics extraction finished but no completed metric rows are available "
                "(all files may have failed). Cannot run prediction."
            ),
        )

    files = [
        {"file_path": row.file_path, "metrics": row.metrics_json}
        for row in completed_rows
    ]

    http_client: httpx.AsyncClient | None = getattr(request.app.state, "http_client", None)
    if http_client is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="HTTP client is not initialized; prediction service is temporarily unavailable.",
        )

    return await ml_client.predict(
        client=http_client,
        ml_base_url=settings.ML_SERVICE_URL,
        api_prefix=settings.API_V1_STR,
        project_id=project_id,
        files=files,
    )


# ──────────────────── Analyze (metrics + SCA) ────────────────────


@router.post(
    "/{project_id}/analyze",
    response_model=AnalyzeStartedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Run metrics extraction and SCA scan for a project",
)
async def analyze_project(
    project_id: uuid.UUID,
    request: Request,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Triggers both JM1 metrics extraction (background) and an SCA scan
    (via the SCA microservice) for the project's GitHub repository.

    Returns 202 immediately with the SCA scan_id so the client can poll
    both metrics status and SCA status independently.
    """
    project = await project_service.get_project(db, current_user, project_id)
    token_encrypted = current_user.github_token_encrypted

    await metrics_repository.delete_by_project(db, project_id)
    await db.commit()

    background_tasks.add_task(
        metrics_extractor.run_extraction,
        project.id,
        project.repo_full_name,
        project.branch,
        project.last_commit_sha,
        token_encrypted,
    )

    http_client: httpx.AsyncClient | None = getattr(request.app.state, "http_client", None)
    scan_id: str | None = None
    if http_client is not None:
        try:
            sca_result = await sca_client.start_scan(
                client=http_client,
                sca_base_url=settings.SCA_SERVICE_URL,
                api_prefix=settings.API_V1_STR,
                repo_full_name=project.repo_full_name,
                enable_llm=True,

            )
            scan_id = sca_result.get("scan_id")
        except HTTPException:
            pass

    return AnalyzeStartedResponse(
        project_id=str(project_id),
        message="Metrics extraction and SCA scan started.",
        scan_id=scan_id,
    )


# ──────────────────── Risk assessment (ML + SCA → FL) ────────────


@router.post(
    "/{project_id}/risk-assess",
    response_model=ProjectRiskAssessmentResponse,
    summary="Run full risk assessment: ML prediction + SCA scores fused via fuzzy logic",
)
async def assess_project_risk(
    project_id: uuid.UUID,
    request: Request,
    scan_id: str | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """End-to-end risk assessment for a project:

    1. Fetch completed JM1 metrics from DB → call ML service for predictions.
    2. If ``scan_id`` is provided, fetch SCA scan results for fuzzy_inputs.
    3. Call FL service to fuse ML defect probabilities + SCA scores into risk levels.

    Query params:
        scan_id: Optional SCA scan UUID. When provided, the SCA severity_score
                 and security_score are included in the fuzzy assessment.
    """
    await project_service.get_project(db, current_user, project_id)

    http_client: httpx.AsyncClient | None = getattr(request.app.state, "http_client", None)
    if http_client is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="HTTP client is not initialized.",
        )

    # ── Step 1: Get ML predictions ───────────────────────────────────
    counts = await metrics_repository.get_status_counts(db, project_id)

    if counts["total"] == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No metrics found. Run /analyze first and wait for extraction to complete.",
        )
    if counts["PENDING"] > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Metrics extraction still in progress "
                f"({counts['COMPLETED']}/{counts['total']} completed). Try again shortly."
            ),
        )

    all_rows = await metrics_repository.get_by_project(db, project_id)
    completed_rows = [
        r for r in all_rows if r.status == ExtractionStatus.COMPLETED and r.metrics_json
    ]
    if not completed_rows:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="No completed metrics available. Cannot run prediction.",
        )

    ml_files = [
        {"file_path": row.file_path, "metrics": row.metrics_json}
        for row in completed_rows
    ]
    ml_result = await ml_client.predict(
        client=http_client,
        ml_base_url=settings.ML_SERVICE_URL,
        api_prefix=settings.API_V1_STR,
        project_id=project_id,
        files=ml_files,
    )

    # ── Step 2: Get per-file SCA fuzzy_inputs (optional) ─────────────
    sca_per_file: dict[str, dict[str, float]] = {}
    if scan_id:
        try:
            sca_result = await sca_client.get_scan_status(
                client=http_client,
                sca_base_url=settings.SCA_SERVICE_URL,
                api_prefix=settings.API_V1_STR,
                scan_id=scan_id,
            )
            fuzzy_inputs = sca_result.get("fuzzy_inputs") or {}
            sca_per_file = fuzzy_inputs.get("per_file", {})
            import logging as _log
            _log.getLogger("project.routes").info(
                "SCA per-file data loaded: %d file(s) with findings (scan_id=%s)",
                len(sca_per_file), scan_id,
            )
        except HTTPException:
            pass
    else:
        import logging as _log
        _log.getLogger("project.routes").warning(
            "No scan_id provided to /risk-assess — severity_score and "
            "security_score will be 0.0 for all files. "
            "Run /analyze first, then pass the scan_id query parameter.",
        )

    # ── Step 3: Call FL service ───────────────────────────────────────
    def _norm(p: str) -> str:
        """Normalise a file path for cross-service matching.

        Both ML (repo-relative POSIX) and SCA (CodeQL SARIF URI) paths
        should reach the same canonical form so the dict look-up succeeds.
        Steps: replace backslashes → strip leading slashes/dots → lower-case.
        """
        return p.replace("\\", "/").lstrip("./").lower()

    sca_normalised = {_norm(k): v for k, v in sca_per_file.items()}

    fl_files = []
    sca_matched = 0
    for p in ml_result.get("predictions", []):
        sca_entry = sca_normalised.get(_norm(p["file_path"]), {})
        if sca_entry:
            sca_matched += 1
        fl_files.append({
            "file_path": p["file_path"],
            "defect_probability": p["defect_probability"],
            "severity_score": sca_entry.get("severity_score", 0.0),
            "security_score": sca_entry.get("security_score", 0.0),
        })

    if sca_per_file and sca_matched == 0:
        import logging as _log
        _log.getLogger("project.routes").warning(
            "scan_id=%s had %d SCA file entries but 0 matched ML file paths — "
            "check that SCA and ML use the same path format (repo-relative POSIX).",
            scan_id, len(sca_per_file),
        )

    return await fl_client.assess_risk(
        client=http_client,
        fl_base_url=settings.FL_SERVICE_URL,
        api_prefix=settings.API_V1_STR,
        project_id=project_id,
        files=fl_files,
    )
