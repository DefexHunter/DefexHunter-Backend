"""Shared repository cloner.

Clones GitHub repos into a persistent workspace directory keyed by
{REPO_WORKSPACE_DIR}/{owner}/{repo}/{branch}/ so that both the
metrics extractor and the SCA service can reuse the same clone.

A .last_sha marker file tracks the last cloned commit SHA.
Re-clones only when the requested SHA differs (efficient for repeated calls).
"""

import logging
import os
import re
import shutil
import subprocess
from pathlib import Path

from app.core.config import settings

logger = logging.getLogger(__name__)


def _safe_path_component(value: str) -> str:
    """Return *value* sanitised for use as a single filesystem path segment.

    Removes or replaces characters that could be exploited for path traversal
    using a single pass regex to avoid order-dependent bypass patterns:

    * null bytes, forward slashes, and back-slashes → replaced with ``_``
    * sequences of two or more consecutive dots (``..``) → replaced with ``_``
    """
    return re.sub(r"[\x00/\\]|\.{2,}", "_", value)


def _clone_path(repo_full_name: str, branch: str) -> Path:
    """Return the deterministic clone directory for a repo+branch.

    All user-supplied path components are sanitised and the final path is
    normalised (without following symlinks) and checked to remain inside
    ``REPO_WORKSPACE_DIR`` to prevent path-traversal attacks.
    """
    workspace = Path(settings.REPO_WORKSPACE_DIR).resolve()
    owner, repo = repo_full_name.split("/", 1)
    safe_owner = _safe_path_component(owner)
    safe_repo = _safe_path_component(repo)
    safe_branch = _safe_path_component(branch)
    # os.path.normpath collapses any residual `.` / `..` without following symlinks;
    # str() is used explicitly since normpath works on strings across platforms.
    clone_dir = Path(os.path.normpath(str(workspace / safe_owner / safe_repo / safe_branch)))
    if not clone_dir.is_relative_to(workspace):
        raise ValueError(
            f"Resolved clone path {clone_dir!r} escapes workspace {workspace!r}"
        )
    return clone_dir


def _read_last_sha(clone_dir: Path) -> str | None:
    marker = clone_dir / ".last_sha"
    if marker.exists():
        return marker.read_text().strip()
    return None


def _write_last_sha(clone_dir: Path, sha: str) -> None:
    (clone_dir / ".last_sha").write_text(sha)


def _do_clone(repo_full_name: str, branch: str, commit_sha: str,
              github_token: str, clone_dir: Path) -> None:
    """Perform the actual git clone (blocking — run inside asyncio.to_thread)."""
    if clone_dir.exists():
        shutil.rmtree(clone_dir, ignore_errors=True)

    clone_dir.parent.mkdir(parents=True, exist_ok=True)

    clone_url = (
        f"https://{github_token}@github.com/{repo_full_name}.git"
        if github_token
        else f"https://github.com/{repo_full_name}.git"
    )

    cmd = [
        "git", "clone",
        "--depth", "1",
        "--single-branch",
        "--branch", branch,
        clone_url,
        str(clone_dir),
    ]

    logger.info("Cloning %s@%s into %s", repo_full_name, branch, clone_dir)
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)

    if result.returncode != 0:
        raise RuntimeError(
            f"git clone failed for {repo_full_name}@{branch}: "
            f"{result.stderr.strip()[:500]}"
        )

    _write_last_sha(clone_dir, commit_sha)
    logger.info("Clone complete: %s (sha=%s)", clone_dir, commit_sha[:8])


def ensure_repo_cloned(
    repo_full_name: str,
    branch: str,
    commit_sha: str,
    github_token: str,
) -> Path:
    """Return the path to a fresh local clone of the repo.

    Blocking function — must be called via asyncio.to_thread() from async code.

    Logic:
      1. If the clone dir exists AND .last_sha matches commit_sha → reuse as-is.
      2. Otherwise → re-clone (handles first run, force-pushes, and SHA updates).
    """
    clone_dir = _clone_path(repo_full_name, branch)

    last_sha = _read_last_sha(clone_dir)
    if last_sha == commit_sha and clone_dir.exists():
        logger.info(
            "Reusing existing clone for %s@%s (sha=%s)",
            repo_full_name, branch, commit_sha[:8],
        )
        return clone_dir

    _do_clone(repo_full_name, branch, commit_sha, github_token, clone_dir)
    return clone_dir

