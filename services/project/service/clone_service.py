"""Temporary authenticated repository cloning helpers.

This module provides short-lived clones for analysis workflows:
- uses an authenticated GitHub HTTPS URL when a token is provided,
- disables interactive git prompts,
- always deletes the temporary clone directory in a finally block.
"""

import asyncio
import os
import re
import shutil
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

import git


def _clone_url_candidates(repo_full_name: str, access_token: str | None) -> list[str]:
    """Return clone URL candidates (public + private auth variants)."""
    public_url = f"https://github.com/{repo_full_name}.git"
    if not access_token:
        return [public_url]

    encoded = quote(access_token, safe="")
    urls = [
        f"https://{encoded}@github.com/{repo_full_name}.git",
        f"https://x-access-token:{encoded}@github.com/{repo_full_name}.git",
        f"https://{access_token}@github.com/{repo_full_name}.git",
    ]

    # Preserve order while removing accidental duplicates.
    deduped: list[str] = []
    for url in urls:
        if url not in deduped:
            deduped.append(url)
    return deduped


def _sanitize_git_error(exc: Exception, access_token: str | None) -> str:
    """Return a short git error message with any token material redacted."""
    if isinstance(exc, git.exc.GitCommandError):
        raw = exc.stderr or exc.stdout or str(exc)
    else:
        raw = str(exc)

    message = " ".join(raw.split())

    if access_token:
        message = message.replace(access_token, "<redacted>")
        encoded = quote(access_token, safe="")
        message = message.replace(encoded, "<redacted>")

    message = re.sub(
        r"https://[^\s@]+@github\.com",
        "https://<redacted>@github.com",
        message,
    )
    return message[:400] if message else "git clone failed"


def _clone_blocking(
    repo_full_name: str,
    target_dir: str,
    access_token: str | None,
    branch: str,
) -> None:
    """Run git clone in a worker thread via GitPython."""
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"

    clone_errors: list[str] = []
    for clone_url in _clone_url_candidates(repo_full_name, access_token):
        try:
            git.Repo.clone_from(
                clone_url,
                target_dir,
                branch=branch,
                single_branch=True,
                depth=1,
                env=env,
            )
            return
        except Exception as exc:
            clone_errors.append(_sanitize_git_error(exc, access_token))

            # Retry once without an explicit branch; this handles cases where
            # the tracked branch was renamed/deleted after project creation.
            try:
                git.Repo.clone_from(
                    clone_url,
                    target_dir,
                    depth=1,
                    env=env,
                )
                return
            except Exception as fallback_exc:
                clone_errors.append(_sanitize_git_error(fallback_exc, access_token))

    detail = clone_errors[-1] if clone_errors else "git clone failed"
    raise RuntimeError(f"Clone failed for {repo_full_name}: {detail}") from None


@asynccontextmanager
async def cloned_repo(
    repo_full_name: str,
    branch: str,
    access_token: str | None = None,
) -> AsyncIterator[Path]:
    """Yield a temporary local clone and always clean it up afterwards."""
    temp_dir = tempfile.mkdtemp(prefix="defexhunter_repo_")
    try:
        await asyncio.to_thread(
            _clone_blocking,
            repo_full_name,
            temp_dir,
            access_token,
            branch,
        )
        yield Path(temp_dir)
    finally:
        await asyncio.to_thread(shutil.rmtree, temp_dir, True)
