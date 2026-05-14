"""Async SCA pipeline orchestrator.

Runs the full scan lifecycle in a background asyncio.Task with an
isolated workspace per scan so multiple scans can execute concurrently.
Scan state is persisted to PostgreSQL via the repository layer.
"""

import asyncio
import logging
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional, Tuple

from ..core.config import settings
from ..db.session import SessionLocal
from ..repositories import sca as sca_repo

from .repository import get_source
from .analyzer import detect_language, process_issues
from .parser import parse_sarif, get_issue_statistics, get_fuzzy_inputs, get_fuzzy_inputs_by_file
from .llm import enrich_issues_with_llm
from .languages import LANGUAGE_CONFIG

logger = logging.getLogger("sca.pipeline")

BASE_WORKSPACE = Path("workspace/scans")

_active_tasks: Dict[uuid.UUID, Tuple[asyncio.Task, Optional[asyncio.subprocess.Process]]] = {}


# ── DB helpers ───────────────────────────────────────────────────────────────

async def _update_status(
    scan_id: uuid.UUID,
    status: str,
    progress: str,
    **kwargs,
) -> None:
    async with SessionLocal() as session:
        await sca_repo.update_scan_status(
            session, scan_id, status=status, progress=progress, **kwargs
        )


async def _mark_failed(scan_id: uuid.UUID, error: str) -> None:
    async with SessionLocal() as session:
        await sca_repo.update_scan_failed(session, scan_id, error_message=error)


async def _persist_results(
    scan_id: uuid.UUID,
    total_issues: int,
    statistics: dict,
    fuzzy_inputs: dict,
    issues: list,
    error_message: Optional[str] = None,
) -> None:
    async with SessionLocal() as session:
        await sca_repo.update_scan_results(
            session,
            scan_id,
            total_issues=total_issues,
            statistics=statistics,
            fuzzy_inputs=fuzzy_inputs,
            issues=issues,
            error_message=error_message,
        )


# ── Workspace helpers ────────────────────────────────────────────────────────

def _scan_workspace(scan_id: uuid.UUID) -> Path:
    return BASE_WORKSPACE / str(scan_id)


def _scan_db_path(scan_id: uuid.UUID) -> Path:
    return _scan_workspace(scan_id) / "codeql-db"


def _scan_sarif_path(scan_id: uuid.UUID) -> Path:
    return _scan_workspace(scan_id) / "results.sarif"


# ── Async CodeQL execution ───────────────────────────────────────────────────

async def _run_codeql_async(
    scan_id: uuid.UUID,
    language: str,
    workspace: Path,
    db_path: Path,
    sarif_path: Path,
) -> None:
    """Run CodeQL database create + analyze as async subprocesses."""
    config = LANGUAGE_CONFIG[language]

    create_cmd = [
        "codeql", "database", "create",
        str(db_path),
        f"--language={config['codeql_lang']}",
        "--source-root", str(workspace),
        "--overwrite",
        f"--threads={settings.CODEQL_THREADS}",
        f"--ram={settings.CODEQL_RAM}",
    ]
    if config.get("buildless", False):
        create_cmd.append("--build-mode=none")

    proc = await asyncio.create_subprocess_exec(
        *create_cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _active_tasks[scan_id] = (_active_tasks[scan_id][0], proc)
    _, stderr = await proc.communicate()

    if proc.returncode != 0:
        raise RuntimeError(
            f"CodeQL database creation failed (exit {proc.returncode}): "
            f"{stderr.decode(errors='replace')[:2000]}"
        )

    analyze_cmd = [
        "codeql", "database", "analyze",
        str(db_path),
        config["queries"],
        "--format=sarifv2.1.0",
        "--output", str(sarif_path),
        f"--threads={settings.CODEQL_THREADS}",
        f"--ram={settings.CODEQL_RAM}",
        "--download",
    ]

    proc = await asyncio.create_subprocess_exec(
        *analyze_cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _active_tasks[scan_id] = (_active_tasks[scan_id][0], proc)
    _, stderr = await proc.communicate()

    if proc.returncode != 0:
        raise RuntimeError(
            f"CodeQL analysis failed (exit {proc.returncode}): "
            f"{stderr.decode(errors='replace')[:2000]}"
        )


# ── Pipeline ─────────────────────────────────────────────────────────────────

async def _run_pipeline(
    scan_id: uuid.UUID,
    source: str,
    source_type: str,
    language: Optional[str],
    enable_llm: bool,
    llm_workers: int,
    github_token: Optional[str],
) -> None:
    """Full scan pipeline executed as a background task."""
    workspace = _scan_workspace(scan_id)
    db_path = _scan_db_path(scan_id)
    sarif_path = _scan_sarif_path(scan_id)

    try:
        await _update_status(
            scan_id, "fetching", "Downloading source code...",
            started_at=datetime.now(timezone.utc),
        )
        source_token = github_token or settings.GITHUB_TOKEN
        await asyncio.to_thread(
            get_source, source, source_type, workspace, source_token
        )

        if not language:
            await _update_status(scan_id, "detecting", "Detecting language...")
            language = await asyncio.to_thread(detect_language, workspace)
            if not language:
                raise ValueError("Could not auto-detect language from source")

        if language not in LANGUAGE_CONFIG:
            raise ValueError(f"Unsupported language: {language}")

        await _update_status(
            scan_id, "analyzing",
            f"Running CodeQL for {LANGUAGE_CONFIG[language]['name']}...",
            language=language,
        )

        await _run_codeql_async(scan_id, language, workspace, db_path, sarif_path)

        await _update_status(scan_id, "parsing", "Parsing results...")
        issues = await asyncio.to_thread(parse_sarif, sarif_path)

        def _compute_stats():
            stats = get_issue_statistics(issues)
            fuzzy = get_fuzzy_inputs(issues, stats)
            per_file_fuzzy = get_fuzzy_inputs_by_file(issues)
            return stats, fuzzy, per_file_fuzzy

        stats, fuzzy, per_file_fuzzy = await asyncio.to_thread(_compute_stats)

        report = await asyncio.to_thread(process_issues, issues, workspace)

        if enable_llm:
            await _update_status(scan_id, "enriching", "Running LLM analysis...")
        report, llm_status = await enrich_issues_with_llm(
            report, enable_llm, settings.HUGGINGFACE_TOKEN, llm_workers,
        )

        llm_warning = None
        if llm_status == "no_token":
            llm_warning = (
                "LLM analysis was requested but HUGGINGFACE_TOKEN is not configured. "
                "Set it in your .env file to enable AI-powered explanations."
            )
            logger.warning("Scan %s: %s", scan_id, llm_warning)

        statistics = {
            "by_severity": fuzzy["severity_counts"],
            "by_category": fuzzy["category_counts"],
            "by_tag": fuzzy["tag_counts"],
        }
        per_file_inputs = {
            fp: {
                "alert_severity": v["alert_severity"],
                "security_severity": v["security_severity"],
            }
            for fp, v in per_file_fuzzy.items()
        }
        fuzzy_inputs = {
            "alert_severity": fuzzy["alert_severity"],
            "security_severity": fuzzy["security_severity"],
            "project_summary": {
                "max_security_severity": max(
                    (v["security_severity"] for v in per_file_inputs.values()),
                    default=0.0,
                ),
                "security_affected_file_count": sum(
                    1 for v in per_file_inputs.values()
                    if v["security_severity"] > 0.0
                ),
                "max_alert_severity": max(
                    (v["alert_severity"] for v in per_file_inputs.values()),
                    default=0.0,
                ),
                "alert_affected_file_count": sum(
                    1 for v in per_file_inputs.values()
                    if v["alert_severity"] > 0.0
                ),
            },
            "per_file": per_file_inputs,
        }

        await _persist_results(
            scan_id,
            total_issues=len(report),
            statistics=statistics,
            fuzzy_inputs=fuzzy_inputs,
            issues=report,
            error_message=llm_warning,
        )
        logger.info("Scan %s completed with %d issues", scan_id, len(report))

    except asyncio.CancelledError:
        await _mark_failed(scan_id, "Scan was cancelled")
        raise
    except Exception as exc:
        logger.exception("Scan %s failed", scan_id)
        await _mark_failed(scan_id, str(exc))
    finally:
        _active_tasks.pop(scan_id, None)
        try:
            await asyncio.to_thread(shutil.rmtree, str(workspace), True)
        except Exception:
            pass


# ── Public API ───────────────────────────────────────────────────────────────

def launch_scan(
    scan_id: uuid.UUID,
    source: str,
    source_type: str,
    language: Optional[str],
    enable_llm: bool,
    llm_workers: int,
    github_token: Optional[str] = None,
) -> None:
    """Create and register a background asyncio.Task for the scan."""
    task = asyncio.create_task(
        _run_pipeline(
            scan_id,
            source,
            source_type,
            language,
            enable_llm,
            llm_workers,
            github_token,
        ),
        name=f"sca-scan-{scan_id}",
    )
    _active_tasks[scan_id] = (task, None)


async def cancel_scan(scan_id: uuid.UUID) -> bool:
    """Cancel a running scan. Returns True if it was active."""
    entry = _active_tasks.get(scan_id)
    if entry is None:
        return False

    task, proc = entry
    if proc and proc.returncode is None:
        proc.kill()
    task.cancel()
    return True
