from __future__ import annotations

import asyncio
from json import JSONDecodeError
import logging
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from zipfile import BadZipFile

from git.exc import GitCommandError
import httpx

from app.core.config import settings
from app.db.session import SessionLocal
from app.modules.scans import repository as scan_repository
from app.modules.static_analysis.codeql_runner import (
    build_analyze_command,
    build_create_command,
    db_cache_key,
    ensure_cache_dirs,
    is_valid_codeql_db,
    result_cache_key,
)
from app.modules.static_analysis.languages import LANGUAGE_CONFIG
from app.modules.static_analysis.llm import enrich_issues_with_llm
from app.modules.static_analysis.sarif_parser import (
    get_fuzzy_inputs,
    get_fuzzy_inputs_by_file,
    get_issue_statistics,
    parse_sarif,
)
from app.modules.static_analysis.service import detect_language, process_issues
from app.modules.static_analysis.source import get_source

logger = logging.getLogger("sca.pipeline")

BASE_WORKSPACE = Path(settings.SCA_WORKSPACE_DIR)

_active_tasks: dict[
    uuid.UUID,
    tuple[asyncio.Task, asyncio.subprocess.Process | None],
] = {}
_codeql_semaphore = asyncio.Semaphore(max(1, settings.SCA_MAX_PARALLEL_CODEQL))
_MAX_ERROR_DETAIL_LENGTH = 1200


def _scan_error_response(
    exc: BaseException,
    *,
    stage: str,
    github_token: str | None = None,
) -> dict:
    raw_detail = _sanitize_error_detail(exc, github_token=github_token)
    message = raw_detail.lower()

    if isinstance(exc, FileNotFoundError):
        if "codeql" in message or stage in {"db_creating", "analyzing"}:
            return _failure_payload(
                503,
                "Static analysis could not start because CodeQL is not available.",
                stage,
                raw_detail,
            )
        return _failure_payload(
            404,
            "The source code location could not be found.",
            stage,
            raw_detail,
        )

    if isinstance(exc, (JSONDecodeError, KeyError, IndexError, TypeError, ValueError)) and stage == "parsing":
        return _failure_payload(
            502,
            "CodeQL finished, but the result file could not be parsed.",
            stage,
            raw_detail,
        )

    if "could not auto-detect language" in message:
        return _failure_payload(
            422,
            "No supported programming language was detected in this repository.",
            stage,
            raw_detail,
        )

    if "unsupported language" in message:
        return _failure_payload(
            400,
            "The selected programming language is not supported for SCA.",
            stage,
            raw_detail,
        )

    if "cannot determine source type" in message or "unknown source type" in message:
        return _failure_payload(
            400,
            "The source type could not be determined.",
            stage,
            raw_detail,
        )

    if "invalid github url" in message:
        return _failure_payload(
            400,
            "The GitHub repository address is not valid.",
            stage,
            raw_detail,
        )

    if isinstance(exc, GitCommandError) or "clone failed" in message or "repository checkout" in message:
        return _git_failure_payload(message, raw_detail, stage)

    if "query suite is missing" in message or "missing local codeql" in message or "packs directory not found" in message:
        return _failure_payload(
            503,
            "Static analysis is missing required CodeQL query packs.",
            stage,
            raw_detail,
        )

    if "manual codeql build mode requires" in message:
        return _failure_payload(
            400,
            "Manual build mode needs a build command.",
            stage,
            raw_detail,
        )

    if "codeql database creation" in message:
        return _failure_payload(
            422,
            "CodeQL could not create a database for this project.",
            stage,
            raw_detail,
        )

    if "codeql analysis" in message:
        return _failure_payload(
            502,
            "CodeQL analysis failed after the database was prepared.",
            stage,
            raw_detail,
        )

    if _permission_error(message):
        return _failure_payload(
            503,
            "The backend could not read or write required scan files.",
            stage,
            raw_detail,
        )

    return _failure_payload(
        500,
        "Static analysis failed unexpectedly.",
        stage,
        raw_detail,
    )


def _cancelled_scan_response(stage: str = "cancelled") -> dict:
    return _failure_payload(499, "The scan was cancelled.", stage, None)


def _git_failure_payload(
    message: str,
    raw_detail: str,
    stage: str,
) -> dict:
    if any(term in message for term in ("authentication failed", "could not read username", "403", "permission denied")):
        return _failure_payload(
            403,
            "The repository could not be accessed with the available GitHub credentials.",
            stage,
            raw_detail,
        )
    if any(term in message for term in ("repository not found", "not found", "404")):
        return _failure_payload(
            404,
            "The GitHub repository could not be found.",
            stage,
            raw_detail,
        )
    if any(term in message for term in ("remote branch", "couldn't find remote ref", "pathspec")):
        return _failure_payload(
            404,
            "The requested branch or commit could not be found.",
            stage,
            raw_detail,
        )
    return _failure_payload(
        502,
        "The repository could not be downloaded.",
        stage,
        raw_detail,
    )


def _failure_payload(
    status_code: int,
    message: str,
    stage: str,
    detail: str | None,
) -> dict:
    payload = {
        "status_code": status_code,
        "message": message,
        "stage": stage,
    }
    if detail:
        payload["detail"] = detail
    return payload


def _sanitize_error_detail(exc: BaseException, *, github_token: str | None) -> str:
    if isinstance(exc, JSONDecodeError):
        raw = f"{exc.msg} at line {exc.lineno}, column {exc.colno}"
    else:
        raw = str(exc)
    text = " ".join(raw.split())
    if github_token:
        text = text.replace(github_token, "<redacted>")
    text = re.sub(r"https://[^:\s/@]+:[^@\s]+@github\.com", "https://<redacted>@github.com", text)
    text = re.sub(r"https://[^\s@]+@github\.com", "https://<redacted>@github.com", text)
    text = re.sub(r"Bearer\s+[A-Za-z0-9._~+/=-]+", "Bearer <redacted>", text, flags=re.IGNORECASE)
    text = _shorten_error_paths(text)
    if len(text) > _MAX_ERROR_DETAIL_LENGTH:
        return text[:_MAX_ERROR_DETAIL_LENGTH].rstrip() + "..."
    return text or exc.__class__.__name__


def _shorten_error_paths(text: str) -> str:
    return re.sub(r"([A-Za-z]:\\[^\s]+)", lambda match: Path(match.group(1)).name, text)


def _permission_error(message: str) -> bool:
    return any(term in message for term in ("permission denied", "access is denied", "read-only", "readonly"))


async def _update_status(
    scan_id: uuid.UUID,
    status: str,
    progress: str,
    **kwargs,
) -> None:
    async with SessionLocal() as session:
        await scan_repository.update_scan_status(
            session,
            scan_id,
            status=status,
            progress=progress,
            **kwargs,
        )


@asynccontextmanager
async def _llm_progress(
    scan_id: uuid.UUID,
    cache_metadata: dict,
) -> AsyncIterator[Callable[[int, int], None]]:
    """Save how many issues the LLM has explained, at most once per second."""
    latest: tuple[int, int] | None = None

    def report(done: int, total: int) -> None:
        nonlocal latest
        latest = (done, total)

    async def save() -> None:
        saved = None
        while True:
            await asyncio.sleep(1)
            if latest != saved:
                saved = latest
                done, total = saved
                await _update_status(
                    scan_id,
                    "llm_enriching",
                    f"Explaining issues with AI ({done}/{total})",
                    cache_metadata={**cache_metadata, "llm_done": done, "llm_total": total},
                )

    saver = asyncio.create_task(save())
    try:
        yield report
    finally:
        # Wait for the saver to stop so it cannot overwrite the final status.
        saver.cancel()
        await asyncio.gather(saver, return_exceptions=True)


async def _mark_failed(scan_id: uuid.UUID, error: dict) -> None:
    async with SessionLocal() as session:
        await scan_repository.update_scan_failed(
            session,
            scan_id,
            error_message=error["message"],
            error_details=error,
        )


async def _persist_risk_ready(
    scan_id: uuid.UUID,
    total_issues: int,
    statistics: dict,
    fuzzy_inputs: dict,
    issues: list,
    cache_metadata: dict,
) -> None:
    async with SessionLocal() as session:
        await scan_repository.update_scan_risk_ready(
            session,
            scan_id,
            total_issues=total_issues,
            statistics=statistics,
            fuzzy_inputs=fuzzy_inputs,
            issues=issues,
            cache_metadata=cache_metadata,
        )


async def _persist_results(
    scan_id: uuid.UUID,
    total_issues: int,
    statistics: dict,
    fuzzy_inputs: dict,
    issues: list,
    cache_metadata: dict,
    error_message: str | None = None,
) -> None:
    async with SessionLocal() as session:
        await scan_repository.update_scan_results(
            session,
            scan_id,
            total_issues=total_issues,
            statistics=statistics,
            fuzzy_inputs=fuzzy_inputs,
            issues=issues,
            cache_metadata=cache_metadata,
            error_message=error_message,
        )


def _scan_workspace(scan_id: uuid.UUID) -> Path:
    return BASE_WORKSPACE / str(scan_id)


def _scan_sarif_path(scan_id: uuid.UUID) -> Path:
    return _scan_workspace(scan_id) / "results.sarif"


def _scan_db_path(scan_id: uuid.UUID) -> Path:
    return _scan_workspace(scan_id) / "codeql-db"


def _cached_db_path(cache_key: str) -> Path:
    return Path(settings.SCA_DB_CACHE_DIR) / cache_key


def _cached_sarif_path(cache_key: str) -> Path:
    return Path(settings.SCA_RESULT_CACHE_DIR) / f"{cache_key}.sarif"


async def _run_codeql_command(
    scan_id: uuid.UUID,
    cmd: list[str],
    failure_label: str,
) -> None:
    async with _codeql_semaphore:
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _active_tasks[scan_id] = (_active_tasks[scan_id][0], process)
        stdout, stderr = await process.communicate()

    if process.returncode != 0:
        output = "\n".join(
            part.strip()
            for part in (
                stdout.decode(errors="replace"),
                stderr.decode(errors="replace"),
            )
            if part.strip()
        )
        raise RuntimeError(
            f"{failure_label} failed (exit {process.returncode}): "
            f"{output[:4000]}"
        )


async def _resolve_codeql_db(
    scan_id: uuid.UUID,
    *,
    source: str,
    source_type: str,
    language: str,
    workspace: Path,
    github_token: str | None,
    branch: str | None,
    commit_sha: str | None,
    build_mode: str,
    build_command: str | None,
    metadata: dict,
) -> tuple[Path, str | None]:
    if not commit_sha:
        db_path = _scan_db_path(scan_id)
        await _create_codeql_db(
            scan_id,
            language,
            workspace,
            db_path,
            build_mode=build_mode,
            build_command=build_command,
            metadata=metadata,
        )
        metadata["db_source"] = "uncached_local_create"
        return db_path, None

    cache_build_mode = _cache_build_mode(language, build_mode, build_command)
    cache_key = db_cache_key(
        source=source,
        source_type=source_type,
        language=language,
        branch=branch,
        commit_sha=commit_sha,
        build_mode=cache_build_mode,
        build_command=build_command if cache_build_mode == "manual" else None,
    )
    db_path = _cached_db_path(cache_key)

    if is_valid_codeql_db(db_path):
        metadata["cache_hit"] = True
        metadata["db_source"] = "local_cache"
        return db_path, cache_key

    await _update_status(scan_id, "db_resolving", "Resolving CodeQL database cache...")
    downloaded = await _try_download_github_db(
        source=source,
        source_type=source_type,
        language=language,
        github_token=github_token,
        commit_sha=commit_sha,
        target_db_path=db_path,
    )
    if downloaded and is_valid_codeql_db(db_path):
        metadata["cache_hit"] = True
        metadata["db_source"] = "github_download"
        return db_path, cache_key

    await _create_codeql_db(
        scan_id,
        language,
        workspace,
        db_path,
        build_mode=build_mode,
        build_command=build_command,
        metadata=metadata,
    )
    metadata["db_source"] = "local_create"
    return db_path, cache_key


async def _create_codeql_db(
    scan_id: uuid.UUID,
    language: str,
    workspace: Path,
    db_path: Path,
    build_mode: str,
    build_command: str | None,
    metadata: dict,
) -> None:
    await _update_status(scan_id, "db_creating", "Creating CodeQL database...")
    failures: list[str] = []
    for candidate_mode, candidate_command in _build_mode_attempts(
        language,
        workspace,
        build_mode,
        build_command,
    ):
        if db_path.exists():
            await asyncio.to_thread(shutil.rmtree, str(db_path), True)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            await _run_codeql_command(
                scan_id,
                build_create_command(
                    language,
                    workspace,
                    db_path,
                    build_mode=candidate_mode,
                    build_command=candidate_command,
                ),
                f"CodeQL database creation ({candidate_mode})",
            )
            metadata["build_mode"] = candidate_mode
            if candidate_command:
                metadata["build_command_source"] = (
                    "request" if build_command else "detected"
                )
            return
        except RuntimeError as exc:
            failures.append(str(exc))
            logger.warning(
                "CodeQL database creation failed for scan %s with build mode %s",
                scan_id,
                candidate_mode,
            )

    raise RuntimeError("\n\n".join(failures))


def _cache_build_mode(
    language: str,
    requested_mode: str,
    build_command: str | None,
) -> str:
    if requested_mode == "manual" or build_command:
        return "manual"
    if requested_mode != "auto":
        return requested_mode
    candidates = _build_mode_candidates(language, requested_mode, build_command)
    return "auto:" + ",".join(candidates)


def _build_mode_candidates(
    language: str,
    requested_mode: str,
    build_command: str | None,
) -> list[str]:
    if requested_mode == "manual" or build_command:
        return ["manual"]
    if requested_mode != "auto":
        return [requested_mode]
    config = LANGUAGE_CONFIG[language]
    return list(config.get("fallback_build_modes") or [config["default_build_mode"]])


def _build_mode_attempts(
    language: str,
    workspace: Path,
    requested_mode: str,
    build_command: str | None,
) -> list[tuple[str, str | None]]:
    if requested_mode == "manual" or build_command:
        return [("manual", build_command)]

    attempts: list[tuple[str, str | None]] = []
    detected_command = _detect_build_command(language, workspace)
    if requested_mode == "auto" and detected_command:
        attempts.append(("manual", detected_command))

    attempts.extend(
        (candidate, None)
        for candidate in _build_mode_candidates(language, requested_mode, build_command)
    )

    deduplicated: list[tuple[str, str | None]] = []
    seen: set[tuple[str, str | None]] = set()
    for attempt in attempts:
        if attempt not in seen:
            deduplicated.append(attempt)
            seen.add(attempt)
    return deduplicated


def _detect_build_command(language: str, workspace: Path) -> str | None:
    if language == "cpp":
        if (workspace / "CMakeLists.txt").exists():
            return "cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build --parallel $(nproc)"
        if any((workspace / name).exists() for name in ("Makefile", "makefile", "GNUmakefile")):
            return "make -j$(nproc)"
    if language == "java":
        if (workspace / "mvnw").exists():
            return "sh ./mvnw -B -DskipTests package"
        if (workspace / "pom.xml").exists():
            return "mvn -B -DskipTests package"
        if (workspace / "gradlew").exists():
            return "sh ./gradlew build -x test --no-daemon"
        if any((workspace / name).exists() for name in ("build.gradle", "build.gradle.kts")):
            return "gradle build -x test --no-daemon"
    if language == "csharp":
        solution = next(workspace.glob("*.sln"), None)
        if solution is not None:
            return f"dotnet build {solution.name}"
        project = next(workspace.glob("*.csproj"), None)
        if project is not None:
            return f"dotnet build {project.name}"
    if language == "go" and (workspace / "go.mod").exists():
        return "go build ./..."
    return None


async def _run_or_reuse_analysis(
    scan_id: uuid.UUID,
    language: str,
    db_path: Path,
    sarif_path: Path,
    db_key: str | None,
    metadata: dict,
) -> None:
    sarif_path.parent.mkdir(parents=True, exist_ok=True)

    cached_sarif = (
        _cached_sarif_path(result_cache_key(db_key, language))
        if db_key
        else None
    )
    if cached_sarif and cached_sarif.exists():
        await asyncio.to_thread(shutil.copy2, cached_sarif, sarif_path)
        metadata["cache_hit"] = True
        metadata["result_source"] = "local_cache"
        return

    await _update_status(scan_id, "analyzing", "Running CodeQL security-and-quality...")
    await _run_codeql_command(
        scan_id,
        build_analyze_command(language, db_path, sarif_path),
        "CodeQL analysis",
    )

    if cached_sarif:
        cached_sarif.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(shutil.copy2, sarif_path, cached_sarif)
    metadata["result_source"] = "local_analyze"


async def _try_download_github_db(
    *,
    source: str,
    source_type: str,
    language: str,
    github_token: str | None,
    commit_sha: str,
    target_db_path: Path,
) -> bool:
    if not settings.SCA_ENABLE_GITHUB_DB_DOWNLOAD:
        return False

    repo_parts = _github_repo_parts(source, source_type)
    if repo_parts is None:
        return False

    owner, repo = repo_parts
    codeql_language = LANGUAGE_CONFIG[language]["codeql_lang"]
    url = (
        f"https://api.github.com/repos/{owner}/{repo}"
        f"/code-scanning/codeql/databases/{codeql_language}"
    )
    headers = {"Accept": "application/vnd.github+json"}
    if github_token:
        headers["Authorization"] = f"Bearer {github_token}"

    target_db_path.parent.mkdir(parents=True, exist_ok=True)
    temp_dir = Path(
        tempfile.mkdtemp(prefix="codeql_db_download_", dir=str(target_db_path.parent))
    )
    zip_path = temp_dir / "database.zip"

    try:
        async with httpx.AsyncClient(
            follow_redirects=True,
            timeout=60.0,
        ) as client:
            metadata_response = await client.get(url, headers=headers)
            if metadata_response.status_code != 200:
                return False
            payload = metadata_response.json()
            if str(payload.get("commit_oid", "")).lower() != commit_sha.lower():
                return False

            zip_headers = dict(headers)
            zip_headers["Accept"] = "application/zip"

            async with client.stream("GET", url, headers=zip_headers) as stream:
                if stream.status_code != 200:
                    return False
                with open(zip_path, "wb") as file_handle:
                    async for chunk in stream.aiter_bytes(chunk_size=8192):
                        file_handle.write(chunk)

        result = await asyncio.to_thread(
            _unbundle_database,
            zip_path,
            temp_dir,
            target_db_path.name,
        )
        if not result:
            return False
        unbundled_path = temp_dir / target_db_path.name
        if target_db_path.exists():
            shutil.rmtree(target_db_path, ignore_errors=True)
        shutil.move(str(unbundled_path), str(target_db_path))
        return True
    except Exception as exc:
        logger.info("GitHub CodeQL DB download skipped: %s", exc)
        return False
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def _unbundle_database(zip_path: Path, target_dir: Path, name: str) -> bool:
    if shutil.which("codeql") is None:
        return False
    try:
        process = subprocess.run(
            [
                "codeql",
                "database",
                "unbundle",
                f"--target={target_dir}",
                f"--name={name}",
                "--",
                str(zip_path),
            ],
            capture_output=True,
            text=True,
            timeout=300,
        )
    except subprocess.TimeoutExpired:
        logger.info("CodeQL database unbundle timed out after 300 seconds")
        return False
    except OSError as exc:
        logger.info("CodeQL database unbundle could not be executed: %s", exc)
        return False
    if process.returncode != 0:
        logger.info("CodeQL database unbundle failed: %s", process.stderr[:500])
        return False
    return True


def _github_repo_parts(source: str, source_type: str) -> tuple[str, str] | None:
    if source_type not in {"auto", "github"} and "github.com" not in source.lower():
        return None
    cleaned = source.strip().rstrip("/")
    cleaned = re.sub(r"^https?://", "", cleaned)
    cleaned = re.sub(r"^github\.com/", "", cleaned)
    parts = cleaned.split("/")
    if len(parts) < 2:
        return None
    return parts[0], parts[1].replace(".git", "")


def _resolve_workspace_commit(workspace: Path) -> str | None:
    git_dir = workspace / ".git"
    if not git_dir.exists():
        return None
    try:
        import git

        return git.Repo(workspace).head.commit.hexsha
    except Exception:
        return None


def _record_timing(timings: dict[str, float], name: str, started_at: float) -> None:
    timings[name] = round(time.perf_counter() - started_at, 3)


def _build_fuzzy_payload(issues: list[dict]) -> tuple[dict, dict]:
    stats = get_issue_statistics(issues)
    fuzzy = get_fuzzy_inputs(issues, stats)
    per_file_fuzzy = get_fuzzy_inputs_by_file(issues)

    statistics = {
        "by_severity": fuzzy["severity_counts"],
        "by_category": fuzzy["category_counts"],
        "by_tag": fuzzy["tag_counts"],
    }
    per_file_inputs = {
        file_path: {
            "alert_severity": values["alert_severity"],
            "security_severity": values["security_severity"],
        }
        for file_path, values in per_file_fuzzy.items()
    }
    fuzzy_inputs = {
        "alert_severity": fuzzy["alert_severity"],
        "security_severity": fuzzy["security_severity"],
        "project_summary": {
            "max_security_severity": max(
                (values["security_severity"] for values in per_file_inputs.values()),
                default=0.0,
            ),
            "security_affected_file_count": sum(
                1
                for values in per_file_inputs.values()
                if values["security_severity"] > 0.0
            ),
            "max_alert_severity": max(
                (values["alert_severity"] for values in per_file_inputs.values()),
                default=0.0,
            ),
            "alert_affected_file_count": sum(
                1
                for values in per_file_inputs.values()
                if values["alert_severity"] > 0.0
            ),
        },
        "per_file": per_file_inputs,
    }
    return statistics, fuzzy_inputs


async def _run_pipeline(
    scan_id: uuid.UUID,
    source: str,
    source_type: str,
    language: str | None,
    enable_llm: bool,
    llm_workers: int,
    github_token: str | None,
    branch: str | None,
    commit_sha: str | None,
    build_mode: str,
    build_command: str | None,
) -> None:
    workspace = _scan_workspace(scan_id)
    sarif_path = _scan_sarif_path(scan_id)
    timings: dict[str, float] = {}
    cache_metadata: dict = {
        "cache_hit": False,
        "db_source": None,
        "result_source": None,
        "llm_status": None,
        "timings": timings,
    }
    stage = "initializing"
    source_token = github_token or settings.GITHUB_TOKEN

    try:
        ensure_cache_dirs()
        started = time.perf_counter()
        stage = "fetching"
        await _update_status(
            scan_id,
            "fetching",
            "Downloading source code...",
            started_at=datetime.now(timezone.utc),
        )
        await asyncio.to_thread(
            get_source,
            source,
            source_type,
            workspace,
            source_token,
            branch,
            commit_sha,
        )
        _record_timing(timings, "fetching", started)

        actual_commit_sha = await asyncio.to_thread(_resolve_workspace_commit, workspace)
        if commit_sha and actual_commit_sha and actual_commit_sha.lower() != commit_sha.lower():
            raise ValueError(
                "Checked-out repository commit does not match requested commit "
                f"({actual_commit_sha[:12]} != {commit_sha[:12]})."
            )
        if not commit_sha:
            commit_sha = actual_commit_sha

        if not language:
            started = time.perf_counter()
            stage = "detecting"
            await _update_status(scan_id, "detecting", "Detecting language...")
            language = await asyncio.to_thread(detect_language, workspace)
            _record_timing(timings, "detecting", started)
            if not language:
                raise ValueError("Could not auto-detect language from source")

        if language not in LANGUAGE_CONFIG:
            stage = "validating"
            raise ValueError(f"Unsupported language: {language}")

        stage = "db_resolving"
        await _update_status(
            scan_id,
            "db_resolving",
            f"Preparing CodeQL database for {LANGUAGE_CONFIG[language]['name']}...",
            language=language,
            cache_metadata=cache_metadata,
        )

        started = time.perf_counter()
        stage = "db_resolving"
        db_path, db_key = await _resolve_codeql_db(
            scan_id,
            source=source,
            source_type=source_type,
            language=language,
            workspace=workspace,
            github_token=source_token,
            branch=branch,
            commit_sha=commit_sha,
            build_mode=build_mode,
            build_command=build_command,
            metadata=cache_metadata,
        )
        _record_timing(timings, "db_resolving_or_creating", started)

        started = time.perf_counter()
        stage = "analyzing"
        await _run_or_reuse_analysis(
            scan_id,
            language,
            db_path,
            sarif_path,
            db_key,
            cache_metadata,
        )
        _record_timing(timings, "analyzing", started)

        started = time.perf_counter()
        stage = "parsing"
        await _update_status(scan_id, "parsing", "Parsing CodeQL results...")
        issues = await asyncio.to_thread(parse_sarif, sarif_path)
        statistics, fuzzy_inputs = await asyncio.to_thread(_build_fuzzy_payload, issues)
        report = await asyncio.to_thread(process_issues, issues, workspace)
        _record_timing(timings, "parsing", started)

        await _persist_risk_ready(
            scan_id,
            total_issues=len(report),
            statistics=statistics,
            fuzzy_inputs=fuzzy_inputs,
            issues=report,
            cache_metadata=cache_metadata,
        )

        if enable_llm:
            stage = "llm_enriching"
            await _update_status(
                scan_id,
                "llm_enriching",
                "Risk inputs ready; running LLM analysis...",
                cache_metadata=cache_metadata,
            )

        started = time.perf_counter()
        stage = "llm_enriching"
        async with _llm_progress(scan_id, cache_metadata) as on_progress:
            report, llm_status = await enrich_issues_with_llm(
                report,
                enable_llm,
                llm_workers,
                on_progress,
            )
        cache_metadata["llm_status"] = llm_status
        _record_timing(timings, "llm_enriching", started)

        llm_warning = None
        if llm_status == "not_configured":
            llm_warning = (
                "LLM analysis was requested but Ollama is not configured. "
                "Set OLLAMA_BASE_URL and OLLAMA_MODEL in the backend environment."
            )
            logger.warning("Scan %s: %s", scan_id, llm_warning)

        await _persist_results(
            scan_id,
            total_issues=len(report),
            statistics=statistics,
            fuzzy_inputs=fuzzy_inputs,
            issues=report,
            cache_metadata=cache_metadata,
            error_message=llm_warning,
        )
        logger.info("Scan %s completed with %d issues", scan_id, len(report))
    except asyncio.CancelledError:
        await _mark_failed(scan_id, _cancelled_scan_response(stage))
        raise
    except Exception as exc:
        logger.exception("Scan %s failed", scan_id)
        await _mark_failed(
            scan_id,
            _scan_error_response(
                exc,
                stage=stage,
                github_token=source_token,
            ),
        )
    finally:
        _active_tasks.pop(scan_id, None)
        try:
            await asyncio.to_thread(shutil.rmtree, str(workspace), True)
        except Exception:
            pass


def launch_scan(
    scan_id: uuid.UUID,
    source: str,
    source_type: str,
    language: str | None,
    enable_llm: bool,
    llm_workers: int,
    github_token: str | None = None,
    branch: str | None = None,
    commit_sha: str | None = None,
    build_mode: str = "auto",
    build_command: str | None = None,
) -> None:
    task = asyncio.create_task(
        _run_pipeline(
            scan_id,
            source,
            source_type,
            language,
            enable_llm,
            llm_workers,
            github_token,
            branch,
            commit_sha,
            build_mode,
            build_command,
        ),
        name=f"sca-scan-{scan_id}",
    )
    _active_tasks[scan_id] = (task, None)


def is_scan_active(scan_id: uuid.UUID) -> bool:
    return scan_id in _active_tasks


async def wait_for_scan_task(scan_id: uuid.UUID) -> None:
    entry = _active_tasks.get(scan_id)
    if entry is not None:
        task, _ = entry
        try:
            await task
        except Exception:
            pass


async def cancel_scan(scan_id: uuid.UUID) -> bool:
    entry = _active_tasks.get(scan_id)
    if entry is None:
        return False

    task, process = entry
    if process and process.returncode is None:
        process.kill()
    task.cancel()
    return True
