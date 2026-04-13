"""SARIF file parsing for CodeQL results (parameterized paths)."""

import json
from collections import defaultdict
from pathlib import Path
from typing import List, Dict, Any, Optional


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
    total = max(stats["total_issues"], 1)

    severity_weights = {"error": 1.0, "warning": 0.5, "note": 0.2}
    severity_score = sum(
        count * severity_weights.get(sev, 0.3)
        for sev, count in stats["by_severity"].items()
    ) / total

    security_tags = ["security", "correctness", "reliability"]
    security_count = sum(
        count for tag, count in stats["by_tag"].items()
        if any(st in tag.lower() for st in security_tags)
    )
    security_score = min(security_count / total, 1.0)

    error_ratio = stats["by_severity"].get("error", 0) / total
    warning_ratio = stats["by_severity"].get("warning", 0) / total

    return {
        "severity_score": round(severity_score, 3),
        "security_score": round(security_score, 3),
        "error_ratio": round(error_ratio, 3),
        "warning_ratio": round(warning_ratio, 3),
        "total_issues": total,
        "tag_counts": stats["by_tag"],
        "severity_counts": stats["by_severity"],
        "category_counts": stats["by_category"],
    }
