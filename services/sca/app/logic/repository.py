"""Repository operations -- source retrieval (parameterized paths)."""

import os
import re
import stat
import shutil
import zipfile
from pathlib import Path
from typing import Optional, Tuple
from urllib.parse import quote

import git


def _remove_readonly(func, path, excinfo):
    """Handle read-only files on Windows."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


def _clean_workspace(workspace: Path) -> None:
    """Remove existing workspace directory."""
    if workspace.exists():
        shutil.rmtree(workspace, onexc=_remove_readonly)


def _flatten_single_root(workspace: Path) -> None:
    """If workspace has single root folder, move contents up."""
    contents = list(workspace.iterdir())
    if len(contents) == 1 and contents[0].is_dir():
        root_folder = contents[0]
        for item in root_folder.iterdir():
            shutil.move(str(item), str(workspace))
        root_folder.rmdir()


def _parse_github_url(url: str) -> Tuple[str, str, Optional[str]]:
    """Parse GitHub URL to extract owner, repo, and optional branch."""
    url = url.strip().rstrip("/")
    url = re.sub(r"^https?://", "", url)
    url = re.sub(r"^github\.com/", "", url)

    parts = url.split("/")
    if len(parts) < 2:
        raise ValueError(f"Invalid GitHub URL: {url}")

    owner = parts[0]
    repo = parts[1].replace(".git", "")
    branch = None

    if len(parts) >= 4 and parts[2] == "tree":
        branch = parts[3]

    return owner, repo, branch


def copy_local_folder(local_path: str, workspace: Path) -> Path:
    """Copy a local folder or file to the workspace."""
    source = Path(local_path)
    if not source.exists():
        raise FileNotFoundError(f"Path not found: {local_path}")

    _clean_workspace(workspace)

    if source.is_file():
        workspace.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, workspace / source.name)
    else:
        shutil.copytree(source, workspace)

    return workspace


def extract_zip(zip_path: str, workspace: Path) -> Path:
    """Extract a ZIP file to the workspace."""
    zip_file = Path(zip_path)
    if not zip_file.exists():
        raise FileNotFoundError(f"ZIP file not found: {zip_path}")

    _clean_workspace(workspace)
    workspace.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_file, "r") as zf:
        zf.extractall(workspace)

    _flatten_single_root(workspace)
    return workspace


def _clone_url_candidates(owner: str, repo: str, github_token: str) -> list[str]:
    base = f"https://github.com/{owner}/{repo}.git"
    if not github_token:
        return [base]

    encoded = quote(github_token, safe="")
    urls = [
        f"https://{encoded}@github.com/{owner}/{repo}.git",
        f"https://x-access-token:{encoded}@github.com/{owner}/{repo}.git",
        f"https://{github_token}@github.com/{owner}/{repo}.git",
    ]

    deduped: list[str] = []
    for url in urls:
        if url not in deduped:
            deduped.append(url)
    return deduped


def _sanitize_git_error(exc: Exception, github_token: str) -> str:
    if isinstance(exc, git.exc.GitCommandError):
        raw = exc.stderr or exc.stdout or str(exc)
    else:
        raw = str(exc)

    message = " ".join(raw.split())
    if github_token:
        message = message.replace(github_token, "<redacted>")
        message = message.replace(quote(github_token, safe=""), "<redacted>")

    message = re.sub(
        r"https://[^\s@]+@github\.com",
        "https://<redacted>@github.com",
        message,
    )
    return message[:400] if message else "git clone failed"


def download_github_repo(
    url: str,
    workspace: Path,
    github_token: str = "",
    branch_override: Optional[str] = None,
    commit_sha: Optional[str] = None,
) -> Path:
    """Clone a GitHub repository into the workspace directory."""
    owner, repo, url_branch = _parse_github_url(url)
    branch = branch_override or url_branch

    _clean_workspace(workspace)
    workspace.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"

    clone_errors: list[str] = []
    for clone_url in _clone_url_candidates(owner, repo, github_token):
        clone_kwargs = {
            "single_branch": True,
            "depth": 1,
            "env": env,
        }
        if branch:
            clone_kwargs["branch"] = branch

        try:
            repo_obj = git.Repo.clone_from(clone_url, str(workspace), **clone_kwargs)
            if commit_sha:
                _checkout_commit(repo_obj, commit_sha)
            return workspace
        except Exception as exc:
            clone_errors.append(_sanitize_git_error(exc, github_token))
            _clean_workspace(workspace)
            workspace.mkdir(parents=True, exist_ok=True)

            # Only fall back to the default branch when the caller did not request one.
            if branch:
                continue

            try:
                repo_obj = git.Repo.clone_from(clone_url, str(workspace), depth=1, env=env)
                if commit_sha:
                    _checkout_commit(repo_obj, commit_sha)
                return workspace
            except Exception as fallback_exc:
                clone_errors.append(_sanitize_git_error(fallback_exc, github_token))
                _clean_workspace(workspace)
                workspace.mkdir(parents=True, exist_ok=True)

    detail = clone_errors[-1] if clone_errors else "git clone failed"
    raise RuntimeError(f"Clone failed for {owner}/{repo}: {detail}") from None


def _checkout_commit(repo_obj: git.Repo, commit_sha: str) -> None:
    """Ensure the workspace is checked out at the requested commit."""
    target = commit_sha.strip()
    if not target:
        return

    current = repo_obj.head.commit.hexsha
    if current.lower() != target.lower():
        repo_obj.git.fetch("--depth", "1", "origin", target)
        repo_obj.git.checkout(target)

    current = repo_obj.head.commit.hexsha
    if current.lower() != target.lower():
        raise RuntimeError(
            f"Repository checkout is at {current[:12]}, expected {target[:12]}"
        )


def get_source(
    source: str,
    source_type: str,
    workspace: Path,
    github_token: str = "",
    branch: Optional[str] = None,
    commit_sha: Optional[str] = None,
) -> Path:
    """Resolve source (URL, path, or ZIP) into the workspace directory."""
    if source_type == "auto":
        source_type = _detect_source_type(source)

    if source_type == "github":
        return download_github_repo(
            source,
            workspace,
            github_token,
            branch_override=branch,
            commit_sha=commit_sha,
        )
    elif source_type == "local":
        return copy_local_folder(source, workspace)
    elif source_type == "zip":
        return extract_zip(source, workspace)
    else:
        raise ValueError(f"Unknown source type: {source_type}")


def _detect_source_type(source: str) -> str:
    """Detect the type of source input."""
    source = source.strip()

    if "github.com" in source.lower():
        return "github"

    if re.match(r"^[\w\-]+/[\w\-\.]+$", source):
        return "github"

    path = Path(source)

    if path.suffix.lower() == ".zip":
        return "zip"

    if path.is_dir() or path.is_file():
        return "local"

    raise ValueError(f"Cannot determine source type for: {source}")
