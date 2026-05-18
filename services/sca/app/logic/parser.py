"""SARIF file parsing for CodeQL results (parameterized paths)."""

import json
from collections import defaultdict
from pathlib import Path
from typing import List, Dict, Any, Optional

ALERT_SEVERITY_WEIGHTS = {"error": 1.0, "warning": 0.5, "note": 0.2}
UNKNOWN_ALERT_SEVERITY_WEIGHT = 0.3


def parse_sarif(sarif_path: Path) -> List[Dict[str, Any]]:
    """Parse the SARIF results file into a list of issue dicts."""
    with open(sarif_path, encoding="utf-8") as f:
        sarif = json.load(f)

    run = sarif["runs"][0]
    rules = {r["id"]: r for r in run["tool"]["driver"]["rules"]}

    issues = []
    for result in run["results"]:
        rule = rules.get(result["ruleId"], {})
        location = result["locations"][0]["physicalLocation"]

        tags = rule.get("properties", {}).get("tags", [])
        security_severity = rule.get("properties", {}).get("security-severity")

        issues.append({
            "rule_id": result["ruleId"],
            "message": result["message"]["text"],
            "severity": rule.get("defaultConfiguration", {}).get("level", "warning"),
            "category": rule.get("properties", {}).get("problem.severity", "MAINTAINABILITY"),
            "tags": tags,
            "security_severity": security_severity,
            "file": location["artifactLocation"]["uri"],
            "line": location["region"].get("startLine", 1),
        })

    return issues


def get_issue_statistics(issues: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregate issue counts by tag, severity, and category."""
    by_tag: Dict[str, int] = defaultdict(int)
    by_severity: Dict[str, int] = defaultdict(int)
    by_category: Dict[str, int] = defaultdict(int)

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
    issues: List[Dict[str, Any]],
) -> Dict[str, Dict[str, Any]]:
    """Compute per-file normalised scores for the fuzzy-logic service."""
    by_file: Dict[str, list] = defaultdict(list)
    for issue in issues:
        by_file[issue["file"]].append(issue)
    return {
        file_path: get_fuzzy_inputs(file_issues)
        for file_path, file_issues in by_file.items()
    }


def get_fuzzy_inputs(
    issues: List[Dict[str, Any]],
    stats: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Compute normalised scores for the fuzzy-logic service."""
    if stats is None:
        stats = get_issue_statistics(issues)
    issue_count = stats["total_issues"]
    denominator = max(issue_count, 1)

    alert_severity = sum(
        count * ALERT_SEVERITY_WEIGHTS.get(
            str(sev).lower(),
            UNKNOWN_ALERT_SEVERITY_WEIGHT,
        )
        for sev, count in stats["by_severity"].items()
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


def _max_security_severity(issues: List[Dict[str, Any]]) -> float:
    """Return max CodeQL security-severity normalized from 0..10 to 0..1."""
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
