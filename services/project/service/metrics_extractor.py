"""Metrics extractor — background task for JM1 metrics extraction.

Runs after project creation via FastAPI BackgroundTasks.
Uses its own DB session (request session is already closed by then).
"""

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.core.security import decrypt_github_token
from app.db.session import SessionLocal
from services.project.service.jm1 import ParallelAnalyzer
from services.project.service.jm1 import aggregate_file_metrics, normalize_path
from services.project.models.file_metrics import FileMetrics, ExtractionStatus
from services.project.repository import metrics_repository
from services.project.service.repo_cloner import ensure_repo_cloned

logger = logging.getLogger(__name__)


def _build_rows(
    project_id: uuid.UUID,
    commit_sha: str,
    file_metrics_dict: dict,
    results_by_path: dict,
) -> list[FileMetrics]:
    """Build FileMetrics ORM rows from aggregation results."""
    rows = []
    for file_path, metrics in file_metrics_dict.items():
        result = results_by_path.get(file_path)
        func_metrics = result.function_metrics if result else []

        rows.append(FileMetrics(
            id=uuid.uuid4(),
            project_id=project_id,
            file_path=file_path,
            commit_sha=commit_sha,
            metrics_json=metrics,
            function_metrics=func_metrics,
            status=ExtractionStatus.COMPLETED,
            created_at=datetime.now(timezone.utc),
        ))
    return rows


async def run_extraction(
    project_id: uuid.UUID,
    repo_full_name: str,
    branch: str,
    commit_sha: str,
    github_token_encrypted: str | None,
) -> None:
    """Extract JM1 metrics for all source files in a project's repo.

    Called as a FastAPI BackgroundTask — runs after the HTTP response is sent.
    Opens its own DB session since the request session is already closed.

    Args:
        project_id: UUID of the newly created project.
        repo_full_name: GitHub repo in 'owner/repo' format.
        branch: Branch name that was cloned.
        commit_sha: The commit SHA stored on the project.
        github_token_encrypted: Encrypted GitHub token from User.github_token_encrypted.
    """
    logger.info(
        "Starting metrics extraction for project=%s repo=%s@%s",
        project_id, repo_full_name, branch,
    )

    # Decrypt token (or empty string for public repos)
    github_token = ""
    if github_token_encrypted:
        try:
            github_token = decrypt_github_token(github_token_encrypted)
        except Exception:
                        logger.warning(
                "Could not decrypt GitHub token for project=%s",
                project_id,
                exc_info=True,
            )

    try:
        # ── Step 1: Ensure repo is cloned / up-to-date ──────────────────────
        clone_dir: Path = await asyncio.to_thread(
            ensure_repo_cloned,
            repo_full_name, branch, commit_sha, github_token,
        )

        # ── Step 2: Run JM1 analysis (CPU-bound → thread) ───────────────────
        logger.info("Running JM1 analysis on %s", clone_dir)
        analyzer = ParallelAnalyzer()
        results = await asyncio.to_thread(analyzer.analyze, str(clone_dir))

        if not results:
            logger.warning("No files analyzed for project=%s", project_id)
            return

        # ── Step 3: Aggregate file-level metrics ─────────────────────────────
        file_metrics_dict = aggregate_file_metrics(results)
        results_by_path = {normalize_path(r.file_path): r for r in results if not r.error}
        rows = _build_rows(project_id, commit_sha, file_metrics_dict, results_by_path)

        # ── Step 4: Persist to DB ────────────────────────────────────────────
        async with SessionLocal() as db:
            await metrics_repository.delete_by_project(db, project_id)
            await metrics_repository.bulk_upsert(db, rows)
            await db.commit()

        logger.info(
            "Metrics extraction complete for project=%s: %d files",
            project_id, len(rows),
        )

    except Exception as exc:
        logger.exception(
            "Metrics extraction failed for project=%s: %s", project_id, exc
        )
        async with SessionLocal() as db:
            await metrics_repository.delete_by_project(db, project_id)
            failed_row = FileMetrics(
                id=uuid.uuid4(),
                project_id=project_id,
                file_path="__extraction_error__",
                commit_sha=commit_sha,
                metrics_json=None,
                function_metrics=None,
                status=ExtractionStatus.FAILED,
                error_message=str(exc)[:2000],
                created_at=datetime.now(timezone.utc),
            )
            db.add(failed_row)
            await db.commit()

