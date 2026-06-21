"""Shared CodeQL command, cache, and pack-validation helpers."""

from __future__ import annotations

import hashlib
import json
import logging
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.modules.static_analysis.languages import LANGUAGE_CONFIG

logger = logging.getLogger("sca.codeql")

CODEQL_BUILD_MODES = {"auto", "none", "autobuild", "manual"}


def ensure_cache_dirs() -> None:
    """Create persistent directories used by the SCA runtime."""
    for raw_path in (
        settings.SCA_WORKSPACE_DIR,
        settings.SCA_DB_CACHE_DIR,
        settings.SCA_RESULT_CACHE_DIR,
        settings.SCA_COMMON_CACHE_DIR,
        settings.SCA_LLM_CACHE_DIR,
    ):
        Path(raw_path).mkdir(parents=True, exist_ok=True)
    _ensure_default_codeql_config()


def build_create_command(
    language: str,
    workspace: Path,
    db_path: Path,
    *,
    build_mode: str,
    build_command: str | None = None,
) -> list[str]:
    """Build the offline-safe CodeQL database-create command."""
    if build_mode not in CODEQL_BUILD_MODES - {"auto"}:
        raise ValueError(f"Unsupported CodeQL build mode: {build_mode}")
    if build_mode == "manual" and not build_command:
        raise ValueError("Manual CodeQL build mode requires a build command.")

    config = LANGUAGE_CONFIG[language]
    cmd = [
        "codeql",
        "database",
        "create",
        str(db_path),
        f"--language={config['codeql_lang']}",
        "--source-root",
        str(workspace),
        "--overwrite",
        f"--threads={settings.CODEQL_THREADS}",
        f"--ram={settings.CODEQL_RAM}",
        f"--common-caches={settings.SCA_COMMON_CACHE_DIR}",
    ]
    if build_mode == "none" and config.get("supports_build_mode_none", False):
        cmd.append("--build-mode=none")
    elif build_mode == "manual":
        cmd.extend(["--command", build_command or ""])
    config_path = Path(settings.SCA_CODEQL_CONFIG_PATH)
    if config_path.exists():
        cmd.append(f"--codescanning-config={config_path}")
    return cmd


def _ensure_default_codeql_config() -> None:
    config_path = Path(settings.SCA_CODEQL_CONFIG_PATH)
    if config_path.exists():
        return

    ignored_paths = [
        item.strip()
        for item in settings.SCA_CODEQL_PATHS_IGNORE.split(",")
        if item.strip()
    ]
    if not ignored_paths:
        return

    lines = ["paths-ignore:"]
    lines.extend(f"  - '{path}'" for path in ignored_paths)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_analyze_command(language: str, db_path: Path, sarif_path: Path) -> list[str]:
    """Build the CodeQL analyze command without runtime pack downloads."""
    return [
        "codeql",
        "database",
        "analyze",
        str(db_path),
        query_spec(language),
        "--format=sarifv2.1.0",
        "--output",
        str(sarif_path),
        f"--threads={settings.CODEQL_THREADS}",
        f"--ram={settings.CODEQL_RAM}",
        "--no-download",
        f"--additional-packs={settings.CODEQL_PACKS_DIR}",
        f"--common-caches={settings.SCA_COMMON_CACHE_DIR}",
    ]


def query_spec(language: str) -> str:
    """Prefer bundled local query suites so scans never resolve packs online."""
    suite_path = bundled_suite_path(language)
    if suite_path.exists():
        return str(suite_path)
    raise RuntimeError(
        "Local CodeQL security-and-quality suite is missing for "
        f"{language}: expected {suite_path}. Rebuild the SCA image or verify "
        f"{settings.CODEQL_PACKS_DIR} contains the downloaded CodeQL query packs."
    )


def bundled_suite_path(language: str) -> Path:
    suite_name = LANGUAGE_CONFIG[language]["security_and_quality_suite"]
    codeql_language = LANGUAGE_CONFIG[language]["codeql_lang"]
    expected_path = (
        Path(settings.CODEQL_ROOT)
        / codeql_language
        / "ql"
        / "src"
        / "codeql-suites"
        / suite_name
    )
    if expected_path.exists():
        return expected_path

    discovered_path = _discover_bundled_suite_path(language, suite_name)
    if discovered_path is not None:
        return discovered_path

    return expected_path


@lru_cache(maxsize=None)
def _discover_bundled_suite_path(language: str, suite_name: str) -> Path | None:
    codeql_language = LANGUAGE_CONFIG[language]["codeql_lang"]
    preferred_parts = (codeql_language, "codeql-suites", suite_name)
    search_roots = [Path(settings.CODEQL_ROOT), Path(settings.CODEQL_PACKS_DIR)]

    candidates: list[Path] = []
    for root in search_roots:
        if root.exists():
            candidates.extend(root.rglob(suite_name))

    candidates = sorted(set(candidates))
    for candidate in candidates:
        candidate_parts = candidate.parts
        if all(part in candidate_parts for part in preferred_parts):
            return candidate
    return candidates[0] if candidates else None


def validate_codeql_pack_installation() -> None:
    """Fail fast if required query packs are not available in the image."""
    packs_dir = Path(settings.CODEQL_PACKS_DIR)
    if not packs_dir.exists() and not _all_bundled_suites_exist():
        raise RuntimeError(
            f"CodeQL packs directory not found: {packs_dir}. "
            "Rebuild the SCA image so query suites are available locally."
        )

    missing = [
        config["pack"]
        for language, config in LANGUAGE_CONFIG.items()
        if not bundled_suite_path(language).exists()
        and not _pack_exists(packs_dir, config["pack"])
    ]
    if missing:
        raise RuntimeError(
            "Missing local CodeQL security-and-quality query suite/pack(s): "
            f"{', '.join(sorted(missing))}. Rebuild the SCA Docker image."
        )


def _pack_exists(packs_dir: Path, pack_name: str) -> bool:
    if not packs_dir.exists():
        return False
    scope, name = pack_name.split("/", 1)
    candidates = [packs_dir / scope / name, packs_dir / name]
    for candidate in candidates:
        if candidate.exists():
            return True
    return any(path.name == name for path in packs_dir.rglob(name))


def _all_bundled_suites_exist() -> bool:
    return all(bundled_suite_path(language).exists() for language in LANGUAGE_CONFIG)


@lru_cache(maxsize=1)
def codeql_version() -> str:
    try:
        result = subprocess.run(
            ["codeql", "version", "--format=json"],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except Exception as exc:
        logger.warning("Could not resolve CodeQL version: %s", exc)
        return "unknown"

    if result.returncode != 0:
        logger.warning("Could not resolve CodeQL version: %s", result.stderr[:300])
        return "unknown"

    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        return result.stdout.strip().splitlines()[0] if result.stdout.strip() else "unknown"
    return str(payload.get("version") or payload.get("unpackedLocation") or "unknown")


@lru_cache(maxsize=1)
def query_pack_fingerprint() -> str:
    """Fingerprint local pack metadata so cache keys change when packs change."""
    packs_dir = Path(settings.CODEQL_PACKS_DIR)
    digest = hashlib.sha256()
    if not packs_dir.exists():
        return "missing"

    metadata_files = [
        path
        for path in packs_dir.rglob("*")
        if path.name in {"qlpack.yml", "codeql-pack.lock.yml", ".codeqlmanifest.json"}
    ]
    if not metadata_files:
        digest.update(str(packs_dir.resolve()).encode())
        return digest.hexdigest()[:16]

    for path in sorted(metadata_files):
        try:
            digest.update(path.relative_to(packs_dir).as_posix().encode())
            digest.update(path.read_bytes())
        except OSError:
            continue
    return digest.hexdigest()[:16]


def db_cache_key(
    *,
    source: str,
    source_type: str,
    language: str,
    branch: str | None,
    commit_sha: str | None,
    build_mode: str,
    build_command: str | None = None,
) -> str:
    return _hash_payload(
        {
            "source": source,
            "source_type": source_type,
            "language": language,
            "branch": branch or "",
            "commit_sha": commit_sha or "",
            "codeql_version": codeql_version(),
            "build_mode": build_mode,
            "build_command_hash": _hash_text(build_command) if build_command else "",
            "query_pack_fingerprint": query_pack_fingerprint(),
        }
    )


def result_cache_key(db_key: str, language: str) -> str:
    return _hash_payload(
        {
            "db_key": db_key,
            "language": language,
            "queries": LANGUAGE_CONFIG[language]["queries"],
            "query_pack_fingerprint": query_pack_fingerprint(),
            "format": "sarifv2.1.0",
        }
    )


def _hash_payload(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _hash_text(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:16]


def is_valid_codeql_db(path: Path) -> bool:
    if not (path.is_dir() and (path / "codeql-database.yml").exists()):
        return False

    # A database must be finalized before we can query it.
    # The CodeQL CLI/Action marks database extraction in-progress with 'inProgress: ...'
    # in the codeql-database.yml metadata file.
    import re
    try:
        yml_content = (path / "codeql-database.yml").read_text(encoding="utf-8")
        if re.search(r"^\s*inProgress\s*:", yml_content, re.MULTILINE):
            logger.warning("CodeQL database at %s exists but is not finalized (inProgress tag found).", path)
            return False
        return True
    except Exception as exc:
        logger.warning("Failed to read/parse codeql-database.yml at %s: %s", path, exc)
        return False
