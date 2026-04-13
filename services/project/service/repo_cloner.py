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
import threading
from pathlib import Path

from app.core.config import settings

logger = logging.getLogger(__name__)

# Per-(repo, branch) locks that serialize concurrent clone/update operations.
# Protected by _LOCK_REGISTRY_LOCK so that lock objects are created atomically.
_CLONE_LOCKS: dict[str, threading.Lock] = {}
_LOCK_REGISTRY_LOCK = threading.Lock()


def _get_clone_lock(repo_full_name: str, branch: str) -> threading.Lock:
    """Return (creating if necessary) the per-(repo, branch) lock."""
    key = f"{repo_full_name}@{branch}"
    with _LOCK_REGISTRY_LOCK:
        if key not in _CLONE_LOCKS:
            _CLONE_LOCKS[key] = threading.Lock()
        return _CLONE_LOCKS[key]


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


def _build_git_env(github_token: str) -> dict[str, str]:
    """Build a non-interactive git environment.

    When a GitHub token is available, authenticate via an HTTP header so git
    operations can access private repos without embedding credentials in the URL.
    """
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "Never"

    if github_token:
        env["GIT_CONFIG_COUNT"] = "1"
        env["GIT_CONFIG_KEY_0"] = "http.extraHeader"
        env["GIT_CONFIG_VALUE_0"] = f"Authorization: Bearer {github_token}"

    return env


def _write_last_sha(clone_dir: Path, sha: str) -> None:
    (clone_dir / ".last_sha").write_text(sha)


def _try_update(clone_dir: Path, branch: str, env: dict[str, str]) -> bool:
    """Try to update an existing shallow clone in-place via fetch/checkout.

    Fetches the latest commit on *branch* and resets the working tree to it.
    Returns True on success, False if the caller must fall back to a full clone.
    """
    # Refresh the remote URL with the current token before fetching.
    subprocess.run(
        ["git", "-C", str(clone_dir), "remote", "set-url", "origin",
         _clone_url("/".join(clone_dir.parts[-3:-1]), github_token)],
        capture_output=True, text=True, timeout=30,
        env=_no_prompt_env(),
    )
    fetch = subprocess.run(
        ["git", "-C", str(clone_dir), "fetch", "--depth", "1", "origin", branch],
        capture_output=True, text=True, timeout=300, env=env,
    )
    if fetch.returncode != 0:
        logger.debug(
            "git fetch failed for %s (will re-clone): %s",
            clone_dir, fetch.stderr.strip()[:200],
        )
        return False

    checkout = subprocess.run(
        ["git", "-C", str(clone_dir), "checkout", "FETCH_HEAD",
         "--force", "--detach"],
        capture_output=True, text=True, timeout=60,
    )
    if checkout.returncode != 0:
        logger.debug(
            "git checkout FETCH_HEAD failed for %s (will re-clone): %s",
            clone_dir, checkout.stderr.strip()[:200],
        )
        return False

    return True


def _do_clone(repo_full_name: str, branch: str, commit_sha: str,
              github_token: str, clone_dir: Path) -> None:
    """Perform the clone or in-place update (blocking — run inside asyncio.to_thread)."""

    clone_url = _clone_url(repo_full_name, github_token)

    env = _build_git_env(github_token)

    if clone_dir.exists():
        if _try_update(clone_dir, branch, env):
            _write_last_sha(clone_dir, commit_sha)
            logger.info("Updated existing clone: %s (sha=%s)", clone_dir, commit_sha[:8])
            return

        logger.info(
            "In-place update failed for %s; removing stale clone at %s",
            repo_full_name, clone_dir,
        )
        shutil.rmtree(clone_dir, ignore_errors=True)

    clone_dir.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        "git", "clone",
        "--depth", "1",
        "--single-branch",
        "--branch", branch,
        clone_url,
        str(clone_dir),
    ]


    logger.info("Cloning %s@%s into %s", repo_full_name, branch, clone_dir)
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=300, env=env)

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

    A per-(repo, branch) lock serializes concurrent callers so that only one
    clone/update operation runs at a time for a given workspace directory,
    preventing races between a writer removing the directory and a reader
    traversing it.

    Logic:
      1. Acquire the per-(repo, branch) lock.
      2. If the clone dir exists AND .last_sha matches commit_sha → reuse as-is.
      3. Try an in-place update via git fetch/checkout.
      4. Fall back to a full re-clone only if the in-place update fails.
    """
    lock = _get_clone_lock(repo_full_name, branch)
    with lock:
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

