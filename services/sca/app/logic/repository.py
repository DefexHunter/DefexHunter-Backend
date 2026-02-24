"""Repository operations -- source retrieval (parameterized paths)."""

import os
import re
import stat
import shutil
import zipfile
import tempfile
from pathlib import Path
from typing import Optional, Tuple

import requests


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


def download_github_repo(
    url: str, workspace: Path, github_token: str = ""
) -> Path:
    """Download a GitHub repository as ZIP via API."""
    owner, repo, branch = _parse_github_url(url)

    if not branch:
        branch = "main"

    api_url = f"https://api.github.com/repos/{owner}/{repo}/zipball/{branch}"
    headers = {"Accept": "application/vnd.github+json"}

    if github_token:
        headers["Authorization"] = f"Bearer {github_token}"

    response = requests.get(api_url, headers=headers, stream=True, timeout=60)

    if response.status_code == 404 and branch == "main":
        api_url = f"https://api.github.com/repos/{owner}/{repo}/zipball/master"
        response = requests.get(api_url, headers=headers, stream=True, timeout=60)

    response.raise_for_status()

    _clean_workspace(workspace)
    workspace.mkdir(parents=True, exist_ok=True)

    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp:
        for chunk in response.iter_content(chunk_size=131072):
            tmp.write(chunk)
        tmp_path = tmp.name

    try:
        with zipfile.ZipFile(tmp_path, "r") as zf:
            zf.extractall(workspace)
        _flatten_single_root(workspace)
    finally:
        os.unlink(tmp_path)

    return workspace


def get_source(
    source: str,
    source_type: str,
    workspace: Path,
    github_token: str = "",
) -> Path:
    """Resolve source (URL, path, or ZIP) into the workspace directory."""
    if source_type == "auto":
        source_type = _detect_source_type(source)

    if source_type == "github":
        return download_github_repo(source, workspace, github_token)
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
