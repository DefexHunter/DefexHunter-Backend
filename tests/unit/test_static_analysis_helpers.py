import json
from pathlib import Path

import pytest


def test_parse_github_url_supports_repo_and_tree_branch():
    from app.modules.static_analysis.source import _parse_github_url

    assert _parse_github_url("https://github.com/org/repo.git") == ("org", "repo", None)
    assert _parse_github_url("github.com/org/repo/tree/main") == ("org", "repo", "main")


def test_parse_github_url_rejects_invalid_value():
    from app.modules.static_analysis.source import _parse_github_url

    with pytest.raises(ValueError, match="Invalid GitHub URL"):
        _parse_github_url("just-owner")


def test_clone_url_candidates_redacts_token_variants():
    from app.modules.static_analysis.source import _clone_url_candidates

    urls = _clone_url_candidates("org", "repo", "token with space")

    assert urls[0] == "https://token%20with%20space@github.com/org/repo.git"
    assert urls[1] == "https://x-access-token:token%20with%20space@github.com/org/repo.git"
    assert urls[2] == "https://token with space@github.com/org/repo.git"


def test_sanitize_git_error_removes_plain_and_encoded_tokens():
    from app.modules.static_analysis.source import _sanitize_git_error

    message = _sanitize_git_error(
        Exception("fatal: https://secret%20token@github.com/org/repo and secret token failed"),
        "secret token",
    )

    assert "secret token" not in message
    assert "secret%20token" not in message
    assert "<redacted>" in message


def test_detect_source_type_for_github_zip_and_unknown(tmp_path):
    from app.modules.static_analysis.source import _detect_source_type

    zip_path = tmp_path / "archive.zip"
    zip_path.write_bytes(b"not-real-zip")

    assert _detect_source_type("org/repo") == "github"
    assert _detect_source_type(str(zip_path)) == "zip"
    with pytest.raises(ValueError, match="Cannot determine source type"):
        _detect_source_type("not a known source")


def test_parse_sarif_extracts_issue_fields(tmp_path: Path):
    from app.modules.static_analysis.sarif_parser import parse_sarif

    sarif_path = tmp_path / "result.sarif"
    sarif_path.write_text(
        json.dumps(
            {
                "runs": [
                    {
                        "tool": {
                            "driver": {
                                "rules": [
                                    {
                                        "id": "py/sql-injection",
                                        "defaultConfiguration": {"level": "error"},
                                        "properties": {
                                            "problem.severity": "SECURITY",
                                            "tags": ["security", "external/cwe/cwe-089"],
                                            "security-severity": "8.8",
                                        },
                                    }
                                ]
                            }
                        },
                        "results": [
                            {
                                "ruleId": "py/sql-injection",
                                "message": {"text": "SQL injection"},
                                "locations": [
                                    {
                                        "physicalLocation": {
                                            "artifactLocation": {"uri": "app/db.py"},
                                            "region": {"startLine": 12},
                                        }
                                    }
                                ],
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    assert parse_sarif(sarif_path) == [
        {
            "rule_id": "py/sql-injection",
            "message": "SQL injection",
            "severity": "error",
            "category": "SECURITY",
            "tags": ["security", "external/cwe/cwe-089"],
            "security_severity": "8.8",
            "file": "app/db.py",
            "line": 12,
        }
    ]


def test_parse_sarif_rejects_missing_runs(tmp_path: Path):
    from app.modules.static_analysis.sarif_parser import parse_sarif

    sarif_path = tmp_path / "bad.sarif"
    sarif_path.write_text(json.dumps({"runs": []}), encoding="utf-8")

    with pytest.raises(ValueError, match="missing runs"):
        parse_sarif(sarif_path)


def test_fuzzy_inputs_aggregate_alert_and_security_severity():
    from app.modules.static_analysis.sarif_parser import get_fuzzy_inputs

    result = get_fuzzy_inputs(
        [
            {
                "severity": "error",
                "category": "SECURITY",
                "tags": ["security"],
                "security_severity": "9.1",
            },
            {
                "severity": "warning",
                "category": "MAINTAINABILITY",
                "tags": ["quality"],
                "security_severity": "bad",
            },
        ]
    )

    assert result["alert_severity"] == 0.75
    assert result["security_severity"] == 0.91
    assert result["total_issues"] == 2
    assert result["severity_counts"] == {"error": 1, "warning": 1}
