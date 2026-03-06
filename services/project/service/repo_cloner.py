"""Shared repository cloner.

Clones GitHub repos into a persistent workspace directory keyed by
{REPO_WORKSPACE_DIR}/{owner}/{repo}/{branch}/ so that both the
metrics extractor and the SCA service can reuse the same clone.

A .last_sha marker file tracks the last cloned commit SHA.
Re-clones only when the requested SHA differs (efficient for repeated calls).
"""

import logging
import shutil
import subprocess
from pathlib import Path

from app.core.config import settings

logger = logging.getLogger(__name__)


def _clone_path(repo_full_name: str, branch: str) -> Path:
    """Return the deterministic clone directory for a repo+branch."""
    owner, repo = repo_full_name.split("/", 1)
    return Path(settings.REPO_WORKSPACE_DIR) / owner / repo / branch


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

    rev_result = subprocess.run(
        ["git", "-C", str(clone_dir), "rev-parse", "HEAD"],
        capture_output=True, text=True, timeout=30,
    )
    if rev_result.returncode != 0:
        raise RuntimeError(
            f"git rev-parse HEAD failed in {clone_dir}: "
            f"{rev_result.stderr.strip()[:500]}"
        )
    actual_sha = rev_result.stdout.strip()
    _write_last_sha(clone_dir, actual_sha)
    logger.info("Clone complete: %s (sha=%s)", clone_dir, actual_sha[:8])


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

