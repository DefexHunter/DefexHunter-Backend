"""Risk analysis and issue processing (parameterized paths)."""

import os
from pathlib import Path
from collections import defaultdict
from typing import List, Dict, Any, Optional

from .settings import SKIP_DIRS
from .languages import LANGUAGE_CONFIG

_SEVERITY_SORT_RANK = {"error": 3, "warning": 2, "note": 1}

_EXT_TO_LANG = {
    ext: lang
    for lang, cfg in LANGUAGE_CONFIG.items()
    for ext in cfg["extensions"]
}


def detect_language(source_path: Path) -> Optional[str]:
    """Auto-detect the primary programming language by file extensions."""
    file_counts: Dict[str, int] = defaultdict(int)
    stack = [str(source_path)]

    while stack:
        current = stack.pop()
        try:
            entries = os.scandir(current)
        except PermissionError:
            continue
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                if not entry.name.startswith(".") and entry.name not in SKIP_DIRS:
                    stack.append(entry.path)
            elif entry.is_file(follow_symlinks=False):
                ext = os.path.splitext(entry.name)[1]
                if ext in _EXT_TO_LANG:
                    file_counts[_EXT_TO_LANG[ext]] += 1

    if not file_counts:
        return None
    return max(file_counts, key=file_counts.get)


def _get_file_lines(file_path: str, workspace: Path, _cache: dict = None) -> list:
    """Read file lines for snippet extraction, using an optional cache dict."""
    if _cache is not None and file_path in _cache:
        return _cache[file_path]
    path = workspace / file_path
    if not path.exists():
        lines = []
    else:
        try:
            lines = path.read_text(errors="ignore").splitlines()
        except Exception:
            lines = []
    if _cache is not None:
        _cache[file_path] = lines
    return lines


def _extract_code(
    file_path: str, line: int, workspace: Path, context_lines: int = 3, _cache: dict = None
) -> str:
    """Extract code snippet around a specific line."""
    lines = _get_file_lines(file_path, workspace, _cache)
    if not lines:
        return ""
    start = max(0, line - 1 - context_lines)
    end = line + context_lines
    return "\n".join(lines[start:end])


def process_issues(
    issues: List[Dict[str, Any]], workspace: Path
) -> List[Dict[str, Any]]:
    """Group issues by rule+file and sort by CodeQL-provided severity signals."""
    grouped: Dict[tuple, list] = defaultdict(list)
    for issue in issues:
        key = (issue["rule_id"], issue["file"])
        grouped[key].append(issue)

    processed = []
    file_cache: Dict[str, list] = {}
    for group in grouped.values():
        base = group[0]
        frequency = len(group)
        code = _extract_code(base["file"], base["line"], workspace, _cache=file_cache)

        processed.append({
            "rule_id": base["rule_id"],
            "file": f"{base['file']}:{base['line']}",
            "category": base["category"],
            "severity": base["severity"],
            "message": base["message"],
            "tags": base.get("tags", []),
            "security_severity": base.get("security_severity"),
            "occurrences": frequency,
            "code": code,
        })

    return sorted(processed, key=_issue_sort_key, reverse=True)


def _issue_sort_key(issue: Dict[str, Any]) -> tuple[float, int, int]:
    return (
        _parse_security_severity(issue.get("security_severity")),
        _SEVERITY_SORT_RANK.get(str(issue.get("severity", "")).lower(), 0),
        int(issue.get("occurrences", 0)),
    )


def _parse_security_severity(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
