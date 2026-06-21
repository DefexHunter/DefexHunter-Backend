import json

import pytest

from app.modules.static_analysis.sarif_parser import (
    get_fuzzy_inputs,
    get_fuzzy_inputs_by_file,
    get_issue_statistics,
    parse_sarif,
)


def _write_sarif(path, payload):
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_parse_sarif_extracts_rule_and_location_fields(tmp_path):
    # Arrange
    sarif_path = tmp_path / "result.sarif"
    _write_sarif(
        sarif_path,
        {
            "runs": [
                {
                    "tool": {
                        "driver": {
                            "rules": [
                                {
                                    "id": "py/test",
                                    "defaultConfiguration": {"level": "error"},
                                    "properties": {
                                        "problem.severity": "SECURITY",
                                        "security-severity": "8.2",
                                        "tags": ["security", "external/cwe/cwe-079"],
                                    },
                                }
                            ]
                        }
                    },
                    "results": [
                        {
                            "ruleId": "py/test",
                            "message": {"text": "Unsafe value"},
                            "locations": [
                                {
                                    "physicalLocation": {
                                        "artifactLocation": {"uri": "app/main.py"},
                                        "region": {"startLine": 12},
                                    }
                                }
                            ],
                        }
                    ],
                }
            ]
        },
    )

    # Act
    issues = parse_sarif(sarif_path)

    # Assert
    assert issues == [
        {
            "rule_id": "py/test",
            "message": "Unsafe value",
            "severity": "error",
            "category": "SECURITY",
            "tags": ["security", "external/cwe/cwe-079"],
            "security_severity": "8.2",
            "file": "app/main.py",
            "line": 12,
        }
    ]


def test_parse_sarif_uses_defaults_for_unknown_rule_and_missing_line(tmp_path):
    # Arrange
    sarif_path = tmp_path / "result.sarif"
    _write_sarif(
        sarif_path,
        {
            "runs": [
                {
                    "tool": {"driver": {"rules": []}},
                    "results": [
                        {
                            "ruleId": "unknown/rule",
                            "message": {"text": "Fallback issue"},
                            "locations": [
                                {
                                    "physicalLocation": {
                                        "artifactLocation": {"uri": "main.py"},
                                        "region": {},
                                    }
                                }
                            ],
                        }
                    ],
                }
            ]
        },
    )

    # Act
    issue = parse_sarif(sarif_path)[0]

    # Assert
    assert issue["severity"] == "warning"
    assert issue["category"] == "MAINTAINABILITY"
    assert issue["tags"] == []
    assert issue["security_severity"] is None
    assert issue["line"] == 1


def test_parse_sarif_raises_for_malformed_sarif(tmp_path):
    # Arrange
    sarif_path = tmp_path / "bad.sarif"
    _write_sarif(sarif_path, {"not_runs": []})

    # Act / Assert
    with pytest.raises(KeyError):
        parse_sarif(sarif_path)


def test_parse_sarif_raises_for_invalid_json(tmp_path):
    # Arrange
    sarif_path = tmp_path / "bad.sarif"
    sarif_path.write_text("{invalid", encoding="utf-8")

    # Act / Assert
    with pytest.raises(json.JSONDecodeError):
        parse_sarif(sarif_path)


def test_issue_statistics_counts_tags_severities_and_categories():
    # Arrange
    issues = [
        {"severity": "error", "category": "SECURITY", "tags": ["a", "b"]},
        {"severity": "warning", "category": "MAINTAINABILITY", "tags": ["a"]},
    ]

    # Act
    stats = get_issue_statistics(
        issues
    )

    # Assert
    assert stats == {
        "by_tag": {"a": 2, "b": 1},
        "by_severity": {"error": 1, "warning": 1},
        "by_category": {"SECURITY": 1, "MAINTAINABILITY": 1},
        "total_issues": 2,
    }


def test_issue_statistics_handles_empty_issue_list():
    # Arrange
    issues = []

    # Act
    stats = get_issue_statistics(issues)

    # Assert
    assert stats == {
        "by_tag": {},
        "by_severity": {},
        "by_category": {},
        "total_issues": 0,
    }


def test_get_fuzzy_inputs_weights_alerts_and_clamps_security_severity():
    # Arrange
    issues = [
        {"severity": "error", "category": "SECURITY", "tags": [], "security_severity": "12"},
        {"severity": "unknown", "category": "OTHER", "tags": [], "security_severity": "bad"},
    ]

    # Act
    inputs = get_fuzzy_inputs(issues)

    # Assert
    assert inputs["alert_severity"] == 0.65
    assert inputs["security_severity"] == 1.0
    assert inputs["total_issues"] == 2


def test_get_fuzzy_inputs_handles_no_issues_without_division_by_zero():
    # Arrange
    issues = []

    # Act
    inputs = get_fuzzy_inputs(issues)

    # Assert
    assert inputs == {
        "alert_severity": 0.0,
        "security_severity": 0.0,
        "total_issues": 0,
        "tag_counts": {},
        "severity_counts": {},
        "category_counts": {},
    }


def test_get_fuzzy_inputs_accepts_precomputed_statistics():
    # Arrange
    issues = []
    stats = {
        "total_issues": 2,
        "by_tag": {"security": 1},
        "by_severity": {"error": 1, "note": 1},
        "by_category": {"SECURITY": 1},
    }

    # Act
    inputs = get_fuzzy_inputs(issues, stats=stats)

    # Assert
    assert inputs["alert_severity"] == 0.6
    assert inputs["tag_counts"] == {"security": 1}
    assert inputs["category_counts"] == {"SECURITY": 1}


def test_get_fuzzy_inputs_by_file_groups_issues_before_scoring():
    # Arrange
    issues = [
        {"file": "a.py", "severity": "error", "category": "SECURITY", "tags": [], "security_severity": "9"},
        {"file": "b.py", "severity": "note", "category": "MAINTAINABILITY", "tags": [], "security_severity": None},
    ]

    # Act
    grouped = get_fuzzy_inputs_by_file(issues)

    # Assert
    assert grouped["a.py"]["alert_severity"] == 1.0
    assert grouped["a.py"]["security_severity"] == 0.9
    assert grouped["b.py"]["alert_severity"] == 0.2
    assert grouped["b.py"]["security_severity"] == 0.0


def test_get_fuzzy_inputs_by_file_handles_empty_issue_list():
    # Arrange
    issues = []

    # Act
    grouped = get_fuzzy_inputs_by_file(issues)

    # Assert
    assert grouped == {}
