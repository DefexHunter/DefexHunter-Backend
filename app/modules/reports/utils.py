"""Formatting, aggregation, and interpretation helpers for reports."""

from datetime import datetime, timezone
from typing import Any

from app.modules.metrics.models import FileMetrics
from app.modules.reports.schemas import ReportSection


READY_SCAN_STATUSES = {"risk_ready", "llm_enriching", "completed"}
IN_PROGRESS_SCAN_STATUSES = {
    "queued",
    "fetching",
    "detecting",
    "db_resolving",
    "db_creating",
    "analyzing",
    "parsing",
}
ANALYSIS_TYPE_ALIASES = {
    "defect_prediction": "defect_prediction",
    "defect-prediction": "defect_prediction",
    "defectpred": "defect_prediction",
    "defect_pred": "defect_prediction",
    "prediction": "defect_prediction",
    "ml": "defect_prediction",
    "sca": "sca",
    "static_analysis": "sca",
    "static-analysis": "sca",
    "fl": "fl",
    "fuzzy_logic": "fl",
    "fuzzy-logic": "fl",
    "fuzzy": "fl",
}


def _status_summary(status_value: str, *, ready_text: str) -> str:
    if status_value == "Ready":
        return ready_text
    if status_value == "Not Started":
        return "No completed analysis data is available yet."
    if status_value == "In Progress":
        return "The analysis is still running; this report will become more useful after it completes."
    if status_value == "Unavailable":
        return "The analysis could not be generated from the currently available data."
    if status_value == "Failed":
        return "The latest analysis failed. Review the appendix notes for the recorded error."
    return f"The current analysis status is {status_value}."


def _summary_bullets(summary: dict[str, Any]) -> list[str]:
    bullets = []
    risk = summary.get("overall_risk_level")
    if risk and risk != "Unavailable":
        bullets.append(f"Overall risk level is {risk}.")
    for key, value in summary.items():
        if key in {"overall_risk_level", "status"} or value in (None, "", {}, [], 0):
            continue
        bullets.append(f"{_label(key)}: {_string_value(value)}.")
        if len(bullets) >= 5:
            break
    if not bullets:
        bullets.append("No completed analysis data is available yet.")
    return bullets


def _dict_table_rows(
    data: dict[str, Any],
    *,
    key_name: str = "metric",
) -> list[dict[str, Any]]:
    return [
        {key_name: _label(key), "value": _string_value(value)}
        for key, value in data.items()
        if value not in (None, "", {}, [])
    ]


def _defect_overall_risk(defect_ratio: float, probabilities: list[float]) -> str:
    highest = max(probabilities) if probabilities else 0.0
    if defect_ratio >= 0.5 or highest >= 0.8:
        return "High"
    if defect_ratio >= 0.25 or highest >= 0.6:
        return "Medium"
    if probabilities:
        return "Low"
    return "Unavailable"


def _probability_band(value: Any) -> str:
    probability = float(value or 0.0)
    if probability >= 0.75:
        return "Very High"
    if probability >= 0.5:
        return "High"
    if probability >= 0.25:
        return "Medium"
    return "Low"


def _count_probability_bands(items: list[dict[str, Any]]) -> dict[str, int]:
    counts = {"Very High": 0, "High": 0, "Medium": 0, "Low": 0}
    for item in items:
        counts[_probability_band(item.get("defect_probability"))] += 1
    return counts


def _top_path_groups(
    items: list[dict[str, Any]],
    *,
    path_key: str,
    weight_key: str,
) -> list[dict[str, Any]]:
    groups: dict[str, list[float]] = {}
    for item in items:
        path = str(item.get(path_key) or "unknown")
        area = path.replace("\\", "/").split("/", 1)[0] or "root"
        groups.setdefault(area, []).append(float(item.get(weight_key) or 0.0))
    rows = [
        {
            "area": area,
            "items": len(values),
            "average_score": _percent(_average(values)),
        }
        for area, values in groups.items()
    ]
    return sorted(rows, key=lambda item: (item["items"], item["average_score"]), reverse=True)[:10]


def _defect_insights(
    *,
    section: ReportSection,
    probability_bands: dict[str, int],
    top_directories: list[dict[str, Any]],
) -> list[str]:
    if section.status != "Ready":
        return section.notes or [_status_summary(section.status, ready_text="")]
    insights = [
        f"{probability_bands.get('Very High', 0) + probability_bands.get('High', 0)} files are in high or very high probability bands.",
        f"The average predicted defect probability is {_percent(section.summary.get('average_defect_probability'))}.",
    ]
    if top_directories:
        insights.append(f"The most concentrated area is {top_directories[0]['area']}.")
    return insights


def _defect_recommendations(risk_level: str, predictions: list[dict[str, Any]]) -> list[str]:
    if not predictions:
        return ["Complete metrics extraction and rerun defect prediction before prioritizing review work."]
    top_files = ", ".join(str(item.get("file_path")) for item in predictions[:3] if item.get("file_path"))
    recommendations = [
        f"Review and test the highest-ranked files first: {top_files}.",
        "Add focused unit or integration tests around files with High and Very High probability bands.",
        "Inspect complex or large files in the risky group for refactoring opportunities.",
    ]
    if risk_level == "High":
        recommendations.insert(0, "Treat this prediction result as a release-blocking review input until the highest-risk files are checked.")
    return recommendations


def _metrics_by_path(rows: list[FileMetrics]) -> dict[str, dict[str, Any]]:
    lookup = {}
    for row in rows:
        if isinstance(row.metrics_json, dict):
            lookup[_normalize_path(row.file_path)] = row.metrics_json
    return lookup


def _metric_value(
    lookup: dict[str, dict[str, Any]],
    file_path: Any,
    metric: str,
) -> float:
    metrics = lookup.get(_normalize_path(str(file_path or "")), {})
    return _round(metrics.get(metric))


def _defect_file_interpretation(
    item: dict[str, Any],
    lookup: dict[str, dict[str, Any]],
) -> str:
    file_path = item.get("file_path") or "This file"
    probability = _percent(item.get("defect_probability"))
    risk_band = _probability_band(item.get("defect_probability")).lower()
    loc_total = _metric_value(lookup, file_path, "LOC_TOTAL")
    complexity = _metric_value(lookup, file_path, "CYCLOMATIC_COMPLEXITY")
    signals = []
    if loc_total:
        signals.append(f"{loc_total:g} total lines")
    if complexity:
        signals.append(f"cyclomatic complexity {complexity:g}")
    signal_text = f" and has {', '.join(signals)}" if signals else ""
    return (
        f"{file_path} is {risk_band} risk with defect probability {probability}"
        f"{signal_text}. Prioritize it for focused tests and code review."
    )


def _testing_priority(item: dict[str, Any]) -> str:
    band = _probability_band(item.get("defect_probability"))
    if band in {"Very High", "High"}:
        return "Test first and review before release."
    if band == "Medium":
        return "Add targeted tests during the next review cycle."
    return "Monitor; test after higher-risk files."


def _normalize_path(value: str) -> str:
    return value.replace("\\", "/").lstrip("./").lower()


def _severity_counts_from_scan(scan: Any | None, issues: list[dict[str, Any]]) -> dict[str, int]:
    statistics = scan.statistics if scan else None
    by_severity = statistics.get("by_severity") if isinstance(statistics, dict) else None
    if isinstance(by_severity, dict) and by_severity:
        return {str(key): int(value or 0) for key, value in by_severity.items()}
    return _count_by(issues, "severity")


def _top_issue_files(issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for issue in issues:
        path = str(issue.get("file") or issue.get("file_path") or "unknown")
        current = grouped.setdefault(
            path,
            {"file_path": path, "issues": 0, "highest_severity": issue.get("severity")},
        )
        current["issues"] += int(issue.get("occurrences") or 1)
        if _severity_rank(issue.get("severity")) > _severity_rank(current.get("highest_severity")):
            current["highest_severity"] = issue.get("severity")
    return sorted(
        grouped.values(),
        key=lambda item: (item["issues"], _severity_rank(item.get("highest_severity"))),
        reverse=True,
    )


def _sca_overall_risk(severity_counts: dict[str, int], status_value: str) -> str:
    if status_value != "Ready":
        return "Unavailable"
    if _sum_keys(severity_counts, {"critical", "error", "high"}) > 0:
        return "High"
    if _sum_keys(severity_counts, {"warning", "medium"}) > 0:
        return "Medium"
    if sum(severity_counts.values()) > 0:
        return "Low"
    return "Low"


def _sca_insights(
    section: ReportSection,
    severity_counts: dict[str, int],
    category_counts: dict[str, int],
    top_files: list[dict[str, Any]],
    cwe_counts: dict[str, int],
    risk_family_counts: dict[str, int],
) -> list[str]:
    if section.status != "Ready":
        return section.notes or [_status_summary(section.status, ready_text="")]
    insights = [
        f"{sum(severity_counts.values())} total SCA findings were available for analysis.",
        f"{_sum_keys(severity_counts, {'critical', 'error', 'high'})} findings are critical, error, or high severity.",
        f"{risk_family_counts.get('security', 0)} findings are security-focused and {risk_family_counts.get('maintainability', 0)} are maintainability or code-quality focused.",
    ]
    category = _top_count_label(category_counts)
    if category:
        insights.append(f"The most common finding category is {category}.")
    cwe = _top_count_label(cwe_counts)
    if cwe:
        insights.append(f"The most repeated CWE pattern is {cwe}.")
    if top_files:
        insights.append(f"The most affected file is {top_files[0]['file_path']} with {top_files[0]['issues']} findings.")
    return insights


def _sca_recommendations(risk_level: str, issues: list[dict[str, Any]]) -> list[str]:
    if not issues:
        return ["Run or complete the SCA scan before making remediation decisions from this report."]
    cwe_counts = _cwe_counts(issues)
    top_cwe = _top_count_label(cwe_counts)
    recommendations = [
        "Fix critical, error, and high severity findings before lower-risk cleanup.",
        "Group remediation by affected file or component to reduce repeated review cycles.",
        "Use the scan categories to route security, quality, and dependency work to the right owner.",
        "Review LLM classifications when available before suppressing a finding as a false positive.",
    ]
    if top_cwe:
        recommendations.insert(1, f"Prioritize the repeated CWE pattern {top_cwe} because it appears across multiple findings.")
    if risk_level == "High":
        recommendations.insert(0, "Start with the highest-severity findings and verify the fixes with a fresh scan.")
    return recommendations


def _extract_cwes(issue: dict[str, Any]) -> list[str]:
    cwes = []
    for tag in issue.get("tags") or []:
        value = str(tag)
        if "cwe-" in value.lower():
            cwes.append(_format_cwe(value.rsplit("/", 1)[-1]))
    return cwes


def _cwe_counts(issues: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for issue in issues:
        for cwe in _extract_cwes(issue):
            counts[cwe] = counts.get(cwe, 0) + int(issue.get("occurrences") or 1)
    return counts


def _security_maintainability_counts(issues: list[dict[str, Any]]) -> dict[str, int]:
    counts = {"security": 0, "maintainability": 0, "other": 0}
    for issue in issues:
        tags = {str(tag).lower() for tag in issue.get("tags") or []}
        category = str(issue.get("category") or "").lower()
        count = int(issue.get("occurrences") or 1)
        if "security" in tags or issue.get("security_severity"):
            counts["security"] += count
        elif "maintainability" in tags or "quality" in tags or category in {"recommendation", "warning", "note"}:
            counts["maintainability"] += count
        else:
            counts["other"] += count
    return counts


def _sca_developer_action(issue: dict[str, Any]) -> str:
    severity = str(issue.get("severity") or "").lower()
    tags = {str(tag).lower() for tag in issue.get("tags") or []}
    if severity in {"critical", "error", "high"} and ("security" in tags or issue.get("security_severity")):
        return "Fix immediately or review manually before release."
    if severity in {"critical", "error", "high"}:
        return "Review soon and fix if reproducible."
    if "maintainability" in tags or "quality" in tags:
        return "Refactor later unless it affects current work."
    return "Review manually; suppress only with justification."


def _llm_field(issue: dict[str, Any], key: str) -> str | None:
    llm_analysis = issue.get("llm_analysis")
    if not isinstance(llm_analysis, dict):
        return None
    value = llm_analysis.get(key)
    return str(value).strip() if value else None


def _fl_risk_distribution(summary: dict[str, Any], file_results: list[dict[str, Any]]) -> dict[str, int]:
    configured = {
        "VERY_HIGH": summary.get("very_high_risk_count"),
        "HIGH": summary.get("high_risk_count"),
        "MEDIUM": summary.get("medium_risk_count"),
        "LOW": summary.get("low_risk_count"),
        "VERY_LOW": summary.get("very_low_risk_count"),
    }
    if any(value is not None for value in configured.values()):
        return {key: int(value or 0) for key, value in configured.items()}
    return _count_by(file_results, "risk_level")


def _fl_insights(
    section: ReportSection,
    risk_distribution: dict[str, int],
    top_files: list[dict[str, Any]],
) -> list[str]:
    if section.status != "Ready":
        return section.notes or [_status_summary(section.status, ready_text="")]
    high_count = _sum_keys(risk_distribution, {"VERY_HIGH", "HIGH", "very_high", "high"})
    insights = [
        f"{high_count} files are classified as HIGH or VERY_HIGH risk.",
        f"The fuzzy risk distribution spans {len([v for v in risk_distribution.values() if v])} populated risk bands.",
    ]
    if top_files:
        insights.append(f"The highest-risk file is {top_files[0]['file_path']} with score {top_files[0]['risk_score']}.")
    return insights


def _fl_recommendations(risk_level: str, top_files: list[dict[str, Any]]) -> list[str]:
    if not top_files:
        return ["Generate fuzzy logic risk results before using this report for prioritization."]
    recommendations = [
        "Address HIGH and VERY_HIGH risk files first because they combine multiple risk signals.",
        "Compare fuzzy risk drivers with defect prediction and SCA details before choosing a fix strategy.",
        "Retest and rescan after remediation to confirm risk-score movement.",
    ]
    if str(risk_level).upper() in {"HIGH", "VERY_HIGH"}:
        recommendations.insert(0, "Treat the top-ranked fuzzy logic files as the first remediation queue.")
    return recommendations


def _format_key_factors(value: Any) -> str:
    if not isinstance(value, list):
        return ""
    factors = []
    for item in value[:3]:
        if not isinstance(item, dict):
            continue
        variable = item.get("variable")
        state = item.get("dominant_state")
        description = item.get("description")
        if variable and state:
            factors.append(f"{variable}: {state}")
        elif description:
            factors.append(str(description))
    return "; ".join(factors)


def _fl_file_interpretation(item: dict[str, Any]) -> str:
    file_path = item.get("file_path") or "This file"
    risk_level = str(item.get("risk_level") or "unknown").replace("_", " ").lower()
    risk_score = _round(item.get("risk_score"))
    defect_probability = _percent(item.get("defect_probability"))
    factors = _format_key_factors(item.get("key_factors"))
    if factors:
        return (
            f"{file_path} is {risk_level} risk with score {risk_score}. "
            f"The main drivers are {factors}; prioritize it for review and targeted tests."
        )
    return (
        f"{file_path} is {risk_level} risk with score {risk_score} and "
        f"defect probability {defect_probability}; review it before lower-risk files."
    )


# -----------------------------------------------------------------------------
# Helpers for the combined report narrative chapters
# -----------------------------------------------------------------------------

def _combined_risk_label(
    defect_ratio: float,
    max_prob: float,
    high_sca: int,
    total_sca_issues: int,
    fl_risk_level: str,
) -> str:
    """Return a human-readable overall risk classification for the introduction."""
    fl = str(fl_risk_level).upper()
    if fl in {"VERY_HIGH", "CRITICAL"} or (defect_ratio > 0.5 and max_prob > 0.8):
        return "Critical"
    if fl == "HIGH" or (defect_ratio > 0.3 or max_prob > 0.6 or high_sca > 10):
        return "High"
    if fl == "MEDIUM" or (defect_ratio > 0.1 or max_prob > 0.4 or high_sca > 3):
        return "Medium"
    return "Low"


def _band_meaning(band: str) -> str:
    b = str(band).lower()
    if "very high" in b or "critical" in b:
        return "Immediate attention required - high probability of latent bugs"
    if "high" in b:
        return "Prioritise for testing and code review before release"
    if "medium" in b:
        return "Include in regression testing; monitor during review"
    if "low" in b:
        return "Routine testing is sufficient; monitor in future cycles"
    return "Very low defect probability; standard review is adequate"


def _severity_priority_label(severity: str) -> str:
    return {
        "critical": "Fix immediately - blocks release",
        "error":    "Fix before release",
        "high":     "Fix before release",
        "warning":  "Fix in current sprint",
        "medium":   "Fix in current sprint",
        "note":     "Address in backlog",
        "low":      "Address in backlog",
        "none":     "Informational",
    }.get(str(severity).lower(), "Review required")


def _cwe_description(cwe: str) -> str:
    """Return a short plain-English description for common CWE identifiers."""
    digits = "".join(ch for ch in cwe if ch.isdigit())
    n = int(digits) if digits else 0
    descriptions = {
        22:  "Path traversal - attacker controls file path",
        78:  "OS command injection",
        79:  "Cross-site scripting (XSS)",
        89:  "SQL injection",
        94:  "Code injection",
        125: "Out-of-bounds read",
        190: "Integer overflow",
        200: "Exposure of sensitive information",
        269: "Improper privilege management",
        285: "Improper authorisation",
        287: "Improper authentication",
        295: "Improper certificate validation",
        306: "Missing authentication for critical function",
        326: "Inadequate encryption strength",
        327: "Use of broken/risky cryptographic algorithm",
        330: "Use of insufficiently random values",
        400: "Uncontrolled resource consumption",
        476: "Null pointer dereference",
        502: "Deserialization of untrusted data",
        561: "Dead code - unreachable code present",
        564: "SQL injection via Hibernate",
        601: "Open redirect",
        611: "XML external entity (XXE) injection",
        676: "Use of potentially dangerous function",
        704: "Incorrect type conversion",
        732: "Incorrect permission assignment for critical resource",
        787: "Out-of-bounds write",
        798: "Use of hard-coded credentials",
        918: "Server-side request forgery (SSRF)",
    }
    return descriptions.get(n, "See CWE reference for details")


def _category_meaning(category: str) -> str:
    c = str(category).lower().strip()
    meanings = {
        "security":        "Vulnerabilities that may be exploited by an attacker",
        "correctness":     "Logic errors that produce wrong results",
        "maintainability": "Code patterns that increase long-term maintenance cost",
        "performance":     "Patterns that degrade runtime speed or resource use",
        "reliability":     "Patterns that increase crash or data-loss risk",
        "style":           "Deviations from coding standards; lower severity",
        "portability":     "Code that may behave differently across environments",
        "dead code":       "Unreachable code that adds unnecessary complexity",
    }
    for key, meaning in meanings.items():
        if key in c:
            return meaning
    return "See individual findings for details"


def _risk_score_interpretation(score: Any) -> str:
    try:
        v = float(score)
    except (TypeError, ValueError):
        return "Score unavailable"
    if v >= 80:
        return "Very high - immediate remediation required"
    if v >= 60:
        return "High - address before the next release"
    if v >= 40:
        return "Medium - include in current sprint planning"
    if v >= 20:
        return "Low - monitor; address in upcoming backlog"
    return "Very low - continue routine practices"


def _risk_level_interpretation(level: str) -> str:
    lvl = str(level).upper().strip()
    return {
        "VERY_HIGH": "Multiple high-severity issues across both ML and SCA analyses",
        "HIGH":      "Significant combined risk; prioritise review of flagged files",
        "MEDIUM":    "Moderate risk; targeted testing will reduce release exposure",
        "LOW":       "Low combined risk; standard practices are sufficient",
        "VERY_LOW":  "Minimal risk detected across all analysis methods",
    }.get(lvl, "Risk level not classified")


def _fl_tier_action(key: str) -> str:
    k = str(key).lower().replace(" ", "_")
    return {
        "very_high": "Fix immediately - do not release until resolved",
        "very_high_risk": "Fix immediately - do not release until resolved",
        "high":      "Fix before release; include in current sprint",
        "high_risk": "Fix before release; include in current sprint",
        "medium":    "Address in upcoming sprint; add regression tests",
        "medium_risk": "Address in upcoming sprint; add regression tests",
        "low":       "Monitor; address in backlog",
        "low_risk":  "Monitor; address in backlog",
        "very_low":  "Routine review sufficient",
        "very_low_risk": "Routine review sufficient",
    }.get(k, "Review and assess individually")


def _fl_file_action(f: dict[str, Any]) -> str:
    risk = str(f.get("risk_level") or "").upper()
    score_raw = f.get("risk_score")
    try:
        score = float(score_raw)
    except (TypeError, ValueError):
        score = 0.0
    prob = str(f.get("defect_probability") or "")
    file_path = f.get("file_path") or "this file"
    if risk in {"VERY_HIGH"} or score >= 80:
        return f"Immediate fix required - do not release {file_path} without review"
    if risk == "HIGH" or score >= 60:
        return "Prioritise for code review and targeted unit tests before release"
    if risk == "MEDIUM" or score >= 40:
        return "Schedule refactoring and add test coverage in the next sprint"
    return "Monitor; standard review is adequate for now"


def _build_defect_bullets(
    *,
    defect_section,
    top_defect_files: list[dict],
    defect_ratio: float,
    max_prob: float,
    defective_files: int,
    total_files: int,
    overall_risk: str,
    metric_lookup: dict,
    probability_bands: dict,
    top_dir_rows: list[dict],
) -> list[str]:
    bullets: list[str] = []

    # Headline finding
    if defect_ratio > 0.5:
        bullets.append(
            f"More than half the codebase ({_percent(defect_ratio)} of {total_files} files) "
            "is predicted defective - this is a significant quality signal that warrants "
            "an intensive test and review cycle before any release."
        )
    elif defect_ratio > 0.2:
        bullets.append(
            f"{defective_files} of {total_files} files ({_percent(defect_ratio)}) are "
            "predicted defective. The affected files are concentrated enough that a "
            "targeted review campaign can address most of the risk."
        )
    else:
        bullets.append(
            f"Only {defective_files} of {total_files} files ({_percent(defect_ratio)}) "
            "are flagged as potentially defective - the codebase is in relatively good shape "
            "from a defect-prediction perspective."
        )

    # Most at-risk file
    if top_defect_files:
        f0 = top_defect_files[0]
        prob0 = float(f0.get("defect_probability") or 0)
        cc = _metric_value(metric_lookup, f0.get("file_path"), "CYCLOMATIC_COMPLEXITY")
        loc = _metric_value(metric_lookup, f0.get("file_path"), "LOC_TOTAL")
        bullets.append(
            f"The highest-risk file is {f0.get('file_path')} with a defect probability "
            f"of {_percent(prob0)}."
            + (f" It has cyclomatic complexity {cc} and {loc} lines of code,"
               " suggesting high structural complexity that is difficult to test exhaustively."
               if cc != " - " else "")
        )

    # Affected directories
    if top_dir_rows:
        area = (top_dir_rows[0].get("area") or top_dir_rows[0].get("module_or_directory") or "")
        if area:
            bullets.append(
                f"The module/directory '{area}' contains the highest concentration of "
                "defect-prone files. Focusing test efforts there will yield the greatest "
                "risk reduction per unit of testing effort."
            )

    # High-complexity files that need unit tests
    complex_files = [
        item for item in top_defect_files
        if float(item.get("defect_probability") or 0) > 0.5
    ]
    if complex_files:
        bullets.append(
            f"{len(complex_files)} file(s) exceed the 50% defect-probability threshold. "
            "Each should have dedicated unit tests covering its branching logic before release."
        )

    # Action recommendation
    if overall_risk in {"Critical", "High"}:
        bullets.append(
            "Recommendation - Halt feature development on the top-risk files and run a "
            "dedicated bug-fixing sprint. Use the defect probabilities as a triage guide: "
            "highest probability files first, then cascade down the ranked list."
        )
    elif overall_risk == "Medium":
        bullets.append(
            "Recommendation - Add unit tests targeting the files above 40% probability. "
            "Pair-programme on the highest-complexity files to surface latent bugs before release."
        )
    else:
        bullets.append(
            "Recommendation - Continue standard testing practices. "
            "Keep complexity metrics monitored in CI to detect regressions early."
        )

    return bullets


def _build_sca_bullets(
    *,
    sca_section,
    severity_counts: dict,
    category_counts: dict,
    cwe_counts: dict,
    risk_family_counts: dict,
    top_issue_files: list[dict],
    total_sca_issues: int,
    high_sca: int,
    sca_risk_level: str,
) -> list[str]:
    bullets: list[str] = []
    security = risk_family_counts.get("security", 0)
    maint = risk_family_counts.get("maintainability", 0)

    # Severity headline
    if high_sca > 0:
        bullets.append(
            f"{high_sca} of {total_sca_issues} finding(s) are classified as high or critical "
            "severity. These represent concrete vulnerabilities or correctness bugs that can "
            "be exploited or cause failures in production - they must be fixed before release."
        )
    else:
        bullets.append(
            f"No high or critical severity findings were detected. "
            f"All {total_sca_issues} finding(s) are medium severity or below."
        )

    # Security vs maintainability split
    if security and maint:
        bullets.append(
            f"The findings split into {security} security-related issue(s) and "
            f"{maint} maintainability or code-quality issue(s). "
            "Prioritise security findings first - they directly affect application safety."
        )
    elif security:
        bullets.append(
            f"All {security} finding(s) are security-related. "
            "Review each one against your threat model and prioritise fixes by exploitability."
        )
    elif maint:
        bullets.append(
            f"The {maint} finding(s) relate to code quality and maintainability rather than "
            "security. They increase long-term technical debt if left unaddressed."
        )

    # Most common CWE
    top_cwe = sorted(cwe_counts.items(), key=lambda kv: kv[1], reverse=True)
    if top_cwe:
        cwe_id, cwe_count = top_cwe[0]
        bullets.append(
            f"The most frequent vulnerability class is {cwe_id} ({_cwe_description(cwe_id)}) "
            f"with {cwe_count} occurrence(s). Consult the CWE reference for remediation guidance."
        )

    # Most affected file
    if top_issue_files:
        worst = top_issue_files[0]
        bullets.append(
            f"The file with the most findings is {worst['file_path']} "
            f"({worst['issues']} issue(s), highest severity: "
            f"{str(worst.get('highest_severity') or 'unknown').title()}). "
            "Refactor or review this file as a priority."
        )

    # Action
    risk_upper = str(sca_risk_level).upper()
    if risk_upper in {"CRITICAL", "HIGH"}:
        bullets.append(
            "Recommendation - Schedule a dedicated security-review sprint. "
            "Use the CWE table to group related findings and fix them batch-by-batch "
            "to avoid regression. Do not deploy until critical/high findings are resolved."
        )
    elif risk_upper == "MEDIUM":
        bullets.append(
            "Recommendation - Address high-severity findings in the current sprint "
            "and create backlog tickets for medium-severity items. "
            "Enable rule suppressions only where findings are confirmed false positives."
        )
    else:
        bullets.append(
            "Recommendation - Incorporate SCA into the CI pipeline to catch new issues "
            "at pull-request time and prevent regressions."
        )

    return bullets


def _build_fl_bullets(
    *,
    fuzzy_section,
    risk_distribution: dict,
    top_fuzzy_files: list[dict],
    fl_risk_level: str,
    fl_label: str,
    overall_risk_score: Any,
    total_fuzzy_files: int,
    outlier_count: int,
    very_high: int,
    high_fl: int,
) -> list[str]:
    bullets: list[str] = []

    # Overall score context
    try:
        score_val = float(overall_risk_score)
    except (TypeError, ValueError):
        score_val = 0.0

    bullets.append(
        f"The project's composite risk score is {overall_risk_score}/100 ({fl_label} risk). "
        + _risk_score_interpretation(score_val)
        + "."
    )

    # High-risk tier count
    tier_count = very_high + high_fl
    if tier_count:
        bullets.append(
            f"{tier_count} file(s) fall into the High or Very High risk tier. "
            "These files are flagged as risky by both the ML defect model and the SCA scanner "
            " -  they carry the greatest combined probability of causing a production defect."
        )
    else:
        bullets.append(
            "No files fall in the High or Very High risk tier - "
            "the combined ML and SCA signals indicate manageable risk across the codebase."
        )

    # Outliers
    if outlier_count:
        bullets.append(
            f"{outlier_count} statistical outlier(s) were detected - files whose composite "
            "risk score is significantly above the project average. "
            "These should be reviewed individually regardless of their absolute score."
        )

    # Top risky file insight
    if top_fuzzy_files:
        f0 = top_fuzzy_files[0]
        bullets.append(
            f"The file with the highest combined risk is {f0.get('file_path')} "
            f"(score {f0.get('risk_score')}, defect probability {f0.get('defect_probability')}). "
            + str(_fl_file_action(f0))
        )

    # How to act on fuzzy results
    fl_upper = str(fl_risk_level).upper()
    if fl_upper in {"VERY_HIGH", "CRITICAL"}:
        bullets.append(
            "Recommendation - Treat the combined-risk report as a release blocker. "
            "Work through the Highest-Risk Files table from top to bottom: fix the SCA "
            "findings in each file, then re-run defect prediction to verify the score drops "
            "before signing off the release."
        )
    elif fl_upper == "HIGH":
        bullets.append(
            "Recommendation - Assign the top-10 highest-risk files to senior developers "
            "for a focused code review. Cross-reference each file against the SCA findings "
            "in Chapter 3 to identify which specific issues are driving the elevated score."
        )
    else:
        bullets.append(
            "Recommendation - Use the risk table as a prioritisation guide for regression "
            "testing. Even at medium or low overall risk, the top-ranked files are the "
            "most cost-effective targets for additional test coverage."
        )

    return bullets


def _metric_status_text(counts: dict[str, int]) -> str:
    return (
        f"{counts.get('COMPLETED', 0)} completed, "
        f"{counts.get('FAILED', 0)} failed, "
        f"{counts.get('PENDING', 0)} pending"
    )


def _sum_keys(data: dict[str, int], keys: set[str]) -> int:
    normalized = {str(key).lower(): int(value or 0) for key, value in data.items()}
    return sum(normalized.get(key.lower(), 0) for key in keys)


def _top_count_label(data: dict[str, int]) -> str | None:
    if not data:
        return None
    key, value = max(data.items(), key=lambda item: item[1])
    return f"{key} ({value})"


def _percent(value: Any) -> str:
    number = float(value or 0.0)
    return f"{_format_number(number * 100, 1)}%"


def _round(value: Any, digits: int = 2) -> int | float:
    return _clean_number(round(float(value or 0.0), digits))


def _string_value(value: Any) -> str:
    if isinstance(value, dict):
        return "; ".join(f"{_label(str(key))}: {val}" for key, val in value.items())
    if isinstance(value, list):
        return f"{len(value)} items"
    if isinstance(value, float | int):
        return _format_number(value)
    return "" if value is None else str(value)


def _label(value: str) -> str:
    return value.replace("_", " ").replace("-", " ").title()


def _format_number(value: float | int, digits: int = 4) -> str:
    number = round(float(value), digits)
    text = f"{number:.{digits}f}".rstrip("0").rstrip(".")
    return text or "0"


def _clean_number(value: float | int) -> int | float:
    number = float(value)
    return int(number) if number.is_integer() else number


def _format_datetime(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _short_commit(value: Any) -> str:
    text = str(value or "")
    return text[:12] if text else "Unavailable"


def _format_cwe(value: str) -> str:
    digits = "".join(ch for ch in value if ch.isdigit())
    return f"CWE-{int(digits)}" if digits else value.upper()


def _cwe_url(value: str) -> str:
    """Return the CWE reference URL for a formatted CWE string such as 'CWE-22'."""
    digits = "".join(ch for ch in value if ch.isdigit())
    if digits:
        return f"https://cwe.mitre.org/data/definitions/{int(digits)}.html"
    return ""


def _number(data: dict | None, key: str) -> float:
    if not isinstance(data, dict):
        return 0.0
    value = data.get(key, 0)
    return float(value or 0)


def _average(values) -> float:
    numbers = list(values)
    if not numbers:
        return 0.0
    return sum(numbers) / len(numbers)


def _count_by(items: list[dict], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        value = str(item.get(key) or "unknown")
        counts[value] = counts.get(value, 0) + 1
    return counts


def _severity_rank(value: str | None) -> int:
    return {
        "critical": 5,
        "error": 4,
        "high": 4,
        "warning": 3,
        "medium": 3,
        "note": 2,
        "low": 2,
        "none": 1,
    }.get(str(value or "").lower(), 0)

__all__ = [
    name
    for name, value in globals().items()
    if (
        name in {"READY_SCAN_STATUSES", "IN_PROGRESS_SCAN_STATUSES", "ANALYSIS_TYPE_ALIASES"}
        or (name.startswith("_") and callable(value) and name != "__builtins__")
    )
]
