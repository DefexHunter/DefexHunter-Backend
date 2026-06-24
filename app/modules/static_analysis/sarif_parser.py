"""SARIF parsing and fuzzy-input shaping helpers."""

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

ALERT_SEVERITY_WEIGHTS = {"error": 1.0, "warning": 0.5, "note": 0.2}
UNKNOWN_ALERT_SEVERITY_WEIGHT = 0.3


def parse_sarif(sarif_path: Path) -> list[dict[str, Any]]:
    with open(sarif_path, encoding="utf-8") as file_handle:
        sarif = json.load(file_handle)

    runs = sarif.get("runs")
    if not isinstance(runs, list) or not runs:
        raise ValueError("SARIF result is missing runs.")

    run = runs[0]
    driver = run.get("tool", {}).get("driver", {})
    rules = {
        rule.get("id"): rule
        for rule in driver.get("rules", [])
        if isinstance(rule, dict) and rule.get("id")
    }

    issues = []
    results = run.get("results", [])
    if not isinstance(results, list):
        raise ValueError("SARIF result has invalid results.")

    for result in results:
        if not isinstance(result, dict):
            continue
        rule_id = result.get("ruleId")
        if not rule_id:
            continue
        rule = rules.get(rule_id, {})
        location = _first_physical_location(result)
        if location is None:
            continue

        tags = rule.get("properties", {}).get("tags", [])
        security_severity = rule.get("properties", {}).get("security-severity")

        issues.append(
            {
                "rule_id": rule_id,
                "message": result.get("message", {}).get("text", ""),
                "severity": rule.get("defaultConfiguration", {}).get("level", "warning"),
                "category": rule.get("properties", {}).get(
                    "problem.severity",
                    "MAINTAINABILITY",
                ),
                "tags": tags,
                "security_severity": security_severity,
                "file": location.get("artifactLocation", {}).get("uri", "unknown"),
                "line": location.get("region", {}).get("startLine", 1),
            }
        )

    return issues


def _first_physical_location(result: dict[str, Any]) -> dict[str, Any] | None:
    locations = result.get("locations", [])
    if not isinstance(locations, list):
        return None
    for location in locations:
        physical = location.get("physicalLocation") if isinstance(location, dict) else None
        if isinstance(physical, dict):
            return physical
    return None


def get_issue_statistics(issues: list[dict[str, Any]]) -> dict[str, Any]:
    by_tag: dict[str, int] = defaultdict(int)
    by_severity: dict[str, int] = defaultdict(int)
    by_category: dict[str, int] = defaultdict(int)

    for issue in issues:
        by_severity[issue["severity"]] += 1
        by_category[issue["category"]] += 1
        for tag in issue.get("tags", []):
            by_tag[tag] += 1

    return {
        "by_tag": dict(by_tag),
        "by_severity": dict(by_severity),
        "by_category": dict(by_category),
        "total_issues": len(issues),
    }


def get_fuzzy_inputs_by_file(
    issues: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    by_file: dict[str, list] = defaultdict(list)
    for issue in issues:
        by_file[issue["file"]].append(issue)
    return {
        file_path: get_fuzzy_inputs(file_issues)
        for file_path, file_issues in by_file.items()
    }


def get_fuzzy_inputs(
    issues: list[dict[str, Any]],
    stats: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if stats is None:
        stats = get_issue_statistics(issues)
    issue_count = stats["total_issues"]
    denominator = max(issue_count, 1)

    alert_severity = sum(
        count * ALERT_SEVERITY_WEIGHTS.get(str(severity).lower(), UNKNOWN_ALERT_SEVERITY_WEIGHT)
        for severity, count in stats["by_severity"].items()
    ) / denominator

    security_severity = _max_security_severity(issues)

    return {
        "alert_severity": round(alert_severity, 3),
        "security_severity": round(security_severity, 3),
        "total_issues": issue_count,
        "tag_counts": stats["by_tag"],
        "severity_counts": stats["by_severity"],
        "category_counts": stats["by_category"],
    }


def _max_security_severity(issues: list[dict[str, Any]]) -> float:
    severities: list[float] = []
    for issue in issues:
        raw_value = issue.get("security_severity")
        if raw_value is None:
            continue
        try:
            value = float(raw_value)
        except (TypeError, ValueError):
            continue
        severities.append(max(0.0, min(value, 10.0)))

    if not severities:
        return 0.0
    return max(severities) / 10.0
