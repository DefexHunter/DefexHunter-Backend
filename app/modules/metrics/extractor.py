"""Background JM1 metrics extraction for app-side project workflows."""

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

import git

from app.core.security import decrypt_github_token
from app.db.session import SessionLocal
from app.modules.metrics.jm1 import (
    ParallelAnalyzer,
    aggregate_file_metrics,
    normalize_path,
)
from app.modules.metrics.models import ExtractionStatus, FileMetrics
from app.modules.projects import repository
from app.modules.repositories.service import cloned_repo

logger = logging.getLogger(__name__)


def _build_rows(
    project_id: uuid.UUID,
    commit_sha: str,
    file_metrics_dict: dict,
    results_by_path: dict,
    clone_dir: Path,
) -> list[FileMetrics]:
    rows: list[FileMetrics] = []
    for key, metrics in file_metrics_dict.items():
        original_abs_path = metrics.get("file_path")
        if not original_abs_path:
            logger.warning("Skipping metrics entry with missing file_path (key=%r)", key)
            continue

        result = results_by_path.get(original_abs_path)
        function_metrics = result.function_metrics if result else []

        try:
            relative_path = Path(original_abs_path).relative_to(clone_dir).as_posix()
        except ValueError:
            logger.warning(
                "Could not make %r relative to %s; using basename only",
                original_abs_path,
                clone_dir,
            )
            relative_path = Path(original_abs_path).name

        rows.append(
            FileMetrics(
                id=uuid.uuid4(),
                project_id=project_id,
                file_path=relative_path,
                commit_sha=commit_sha,
                metrics_json={k: v for k, v in metrics.items() if k != "file_path"},
                function_metrics=function_metrics,
                status=ExtractionStatus.COMPLETED,
                created_at=datetime.now(timezone.utc),
            )
        )
    return rows


async def run_extraction(
    project_id: uuid.UUID,
    repo_full_name: str,
    branch: str,
    commit_sha: str,
    github_token_encrypted: str | None,
) -> None:
    """Extract JM1 metrics for all supported files in a project repository."""
    logger.warning(
        "Starting metrics extraction for project=%s repo=%s@%s token_encrypted_present=%s",
        project_id,
        repo_full_name,
        branch,
        bool(github_token_encrypted),
    )
    analyzed_commit_sha = commit_sha

    try:
        github_token: str | None = None
        if github_token_encrypted:
            try:
                github_token = decrypt_github_token(github_token_encrypted)
            except Exception:
                raise RuntimeError("Could not decrypt stored GitHub token.") from None

        async with cloned_repo(repo_full_name, branch, github_token) as clone_dir:
            try:
                analyzed_commit_sha = git.Repo(clone_dir).head.commit.hexsha
            except (git.exc.GitError, OSError) as exc:
                logger.warning(
                    "Could not resolve cloned HEAD SHA for project=%s; using stored SHA: %s: %s",
                    project_id,
                    type(exc).__name__,
                    exc,
                )

            analyzer = ParallelAnalyzer()
            results = await asyncio.to_thread(analyzer.analyze, str(clone_dir))
            if not results:
                raise RuntimeError("No analyzable source files were found.")

            file_metrics_dict = aggregate_file_metrics(results)
            results_by_path = {
                normalize_path(result.file_path): result
                for result in results
                if not result.error
            }
            rows = _build_rows(
                project_id,
                analyzed_commit_sha,
                file_metrics_dict,
                results_by_path,
                clone_dir,
            )
            for result in results:
                if not result.error:
                    continue
                try:
                    relative_path = Path(result.file_path).relative_to(clone_dir).as_posix()
                except ValueError:
                    relative_path = Path(result.file_path).name
                rows.append(
                    FileMetrics(
                        id=uuid.uuid4(),
                        project_id=project_id,
                        file_path=relative_path,
                        commit_sha=analyzed_commit_sha,
                        metrics_json=None,
                        function_metrics=None,
                        status=ExtractionStatus.FAILED,
                        error_message=str(result.error)[:2000],
                        created_at=datetime.now(timezone.utc),
                    )
                )

            if not any(row.status == ExtractionStatus.COMPLETED for row in rows):
                raise RuntimeError("Metrics extraction failed for every source file.")

            async with SessionLocal() as db:
                await repository.delete_by_project(db, project_id)
                await repository.bulk_upsert(db, rows)
                await db.commit()

        logger.info(
            "Metrics extraction complete for project=%s: %d files",
            project_id,
            len(rows),
        )
    except Exception as exc:
        logger.exception("Metrics extraction failed for project=%s: %s", project_id, exc)
        try:
            async with SessionLocal() as db:
                await repository.delete_by_project(db, project_id)
                db.add(
                    FileMetrics(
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
                )
                await db.commit()
        except Exception:
            logger.exception("Could not persist metrics failure for project=%s", project_id)
