"""Static-analysis helpers used by the root scan pipeline."""

import os
from collections import defaultdict
from pathlib import Path
from urllib.parse import unquote
from typing import Any

from app.modules.static_analysis.languages import LANGUAGE_CONFIG
from app.modules.static_analysis.settings import SKIP_DIRS

_SEVERITY_SORT_RANK = {"error": 3, "warning": 2, "note": 1}
_EXT_TO_LANG = {
    extension: language
    for language, config in LANGUAGE_CONFIG.items()
    for extension in config["extensions"]
}


def detect_language(source_path: Path) -> str | None:
    file_counts: dict[str, int] = defaultdict(int)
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
                extension = os.path.splitext(entry.name)[1]
                if extension in _EXT_TO_LANG:
                    file_counts[_EXT_TO_LANG[extension]] += 1

    if not file_counts:
        return None
    return max(file_counts, key=file_counts.get)


def process_issues(
    issues: list[dict[str, Any]],
    workspace: Path,
) -> list[dict[str, Any]]:
    grouped: dict[tuple, list] = defaultdict(list)
    for issue in issues:
        key = (issue["rule_id"], issue["file"])
        grouped[key].append(issue)

    processed = []
    file_cache: dict[str, list] = {}
    for group in grouped.values():
        base = group[0]
        frequency = len(group)
        code = _extract_code(base["file"], base["line"], workspace, _cache=file_cache)

        processed.append(
            {
                "rule_id": base["rule_id"],
                "file": f"{base['file']}:{base['line']}",
                "category": base["category"],
                "severity": base["severity"],
                "message": base["message"],
                "tags": base.get("tags", []),
                "security_severity": base.get("security_severity"),
                "occurrences": frequency,
                "code": code,
            }
        )

    return sorted(processed, key=_issue_sort_key, reverse=True)


def _get_file_lines(file_path: str, workspace: Path, _cache: dict | None = None) -> list:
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
    file_path: str,
    line: int,
    workspace: Path,
    context_lines: int = 3,
    _cache: dict | None = None,
) -> str:
    file_path = Path(unquote(file_path))
    lines = _get_file_lines(file_path, workspace, _cache)
    if not lines:
        return ""
    start = max(0, line - 1 - context_lines)
    end = line + context_lines
    return "\n".join(lines[start:end])


def _issue_sort_key(issue: dict[str, Any]) -> tuple[float, int, int]:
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
