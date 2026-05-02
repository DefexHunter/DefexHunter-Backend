"""Metrics extractor — background task for JM1 metrics extraction.

Runs after project creation via FastAPI BackgroundTasks.
Uses its own DB session (request session is already closed by then).
"""

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

import git
from app.core.security import decrypt_github_token
from app.db.session import SessionLocal
from services.project.service.jm1 import ParallelAnalyzer
from services.project.service.jm1 import aggregate_file_metrics, normalize_path
from services.project.models.file_metrics import FileMetrics, ExtractionStatus
from services.project.repository import metrics_repository
from services.project.service.clone_service import cloned_repo

logger = logging.getLogger(__name__)


def _build_rows(
    project_id: uuid.UUID,
    commit_sha: str,
    file_metrics_dict: dict,
    results_by_path: dict,
    clone_dir: Path,
) -> list[FileMetrics]:
    """Build FileMetrics ORM rows from aggregation results."""
    rows = []
    for _key, metrics in file_metrics_dict.items():
        # The aggregator stores the original absolute path in the metrics dict.
        # Use it to (a) look up the FileResult for function_metrics and
        # (b) compute a repo-relative POSIX path (no absolute paths in DB).
        original_abs_path = metrics.get("file_path")
        if not original_abs_path:
            logger.warning(
                "Skipping metrics entry with missing file_path (key=%r)", _key
            )
            continue

        result = results_by_path.get(original_abs_path)
        func_metrics = result.function_metrics if result else []

        try:
            rel_path = Path(original_abs_path).relative_to(clone_dir).as_posix()
        except ValueError:
            # Defensive fallback: should not happen when clone_dir is correct
            logger.warning(
                "Could not make %r relative to %s; using basename only",
                original_abs_path, clone_dir,
            )
            rel_path = Path(original_abs_path).name

        rows.append(FileMetrics(
            id=uuid.uuid4(),
            project_id=project_id,
            file_path=rel_path,
            commit_sha=commit_sha,
            # Keep canonical file path in the dedicated DB column only.
            metrics_json={k: v for k, v in metrics.items() if k != "file_path"},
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
    logger.warning(
        "Starting metrics extraction for project=%s repo=%s@%s token_encrypted_present=%s",
        project_id, repo_full_name, branch, bool(github_token_encrypted),
    )
    analyzed_commit_sha = commit_sha

    try:
        # Decrypt only when we are about to clone.
        github_token: str | None = None
        if github_token_encrypted:
            try:
                github_token = decrypt_github_token(github_token_encrypted)
            except Exception:
                raise RuntimeError("Could not decrypt stored GitHub token.") from None

        # ── Step 1: Clone into a temporary directory (always cleaned up) ─────
        async with cloned_repo(repo_full_name, branch, github_token) as clone_dir:
            try:
                analyzed_commit_sha = git.Repo(clone_dir).head.commit.hexsha
            except (git.exc.GitError, OSError) as exc:
                logger.warning(
                    "Could not resolve cloned HEAD SHA for project=%s; using stored SHA: %s: %s",
                    project_id, type(exc).__name__, exc,
                )

            # ── Step 2: Run JM1 analysis (CPU-bound → thread) ────────────────
            logger.info("Running JM1 analysis on %s", clone_dir)
            analyzer = ParallelAnalyzer()
            results = await asyncio.to_thread(analyzer.analyze, str(clone_dir))

            if not results:
                logger.warning("No files analyzed for project=%s", project_id)
                return

            # ── Step 3: Aggregate file-level metrics ─────────────────────────
            file_metrics_dict = aggregate_file_metrics(results)
            results_by_path = {normalize_path(r.file_path): r for r in results if not r.error}
            rows = _build_rows(
                project_id,
                analyzed_commit_sha,
                file_metrics_dict,
                results_by_path,
                clone_dir,
            )

            # ── Step 4: Persist to DB ────────────────────────────────────────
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
                commit_sha=analyzed_commit_sha,
                metrics_json=None,
                function_metrics=None,
                status=ExtractionStatus.FAILED,
                error_message=str(exc)[:2000],
                created_at=datetime.now(timezone.utc),
            )
            db.add(failed_row)
            await db.commit()
