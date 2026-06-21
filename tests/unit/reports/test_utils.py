import pytest

from app.modules.reports.schemas import ReportSection
from app.modules.reports.utils import (
    count_probability_bands,
    defect_insights,
    defect_overall_risk,
    files_with_most_issues,
    probability_band,
    sca_overall_risk,
    severity_rank,
    summary_bullets,
    top_path_groups,
)


def test_probability_band_boundaries_and_empty_values():
    # Arrange
    cases = [
        (0.75, "Very High"),
        ("0.75", "Very High"),
        (0.5, "High"),
        (0.25, "Medium"),
        (0.24, "Low"),
        (None, "Low"),
        ("", "Low"),
    ]

    # Act / Assert
    for value, expected in cases:
        assert probability_band(value) == expected


def test_probability_band_rejects_non_numeric_values():
    # Arrange
    value = "not-a-number"

    # Act / Assert
    with pytest.raises(ValueError):
        probability_band(value)


def test_defect_overall_risk_uses_ratio_and_highest_probability():
    # Arrange
    cases = [
        (0.5, [0.1], "High"),
        (0.1, [0.8], "High"),
        (0.25, [0.2], "Medium"),
        (0.1, [0.6], "Medium"),
        (0.1, [0.2], "Low"),
        (0.0, [], "Unavailable"),
    ]

    # Act / Assert
    for defect_ratio, probabilities, expected in cases:
        assert defect_overall_risk(defect_ratio, probabilities) == expected


def test_count_probability_bands_counts_all_risk_bands():
    # Arrange
    items = [
        {"defect_probability": 0.9},
        {"defect_probability": 0.6},
        {"defect_probability": 0.3},
        {"defect_probability": 0.1},
    ]

    # Act
    counts = count_probability_bands(items)

    # Assert
    assert counts == {"Very High": 1, "High": 1, "Medium": 1, "Low": 1}


def test_count_probability_bands_handles_empty_items():
    # Arrange
    items = []

    # Act
    counts = count_probability_bands(items)

    # Assert
    assert counts == {"Very High": 0, "High": 0, "Medium": 0, "Low": 0}


def test_top_path_groups_groups_by_top_level_directory_and_limits_results():
    # Arrange
    items = [{"file_path": f"dir{i}/file.py", "score": 0.1} for i in range(12)] + [
        {"file_path": "app/a.py", "score": 0.5},
        {"file_path": "app/b.py", "score": 1.0},
        {"file_path": "tests/test_a.py", "score": 0.2},
    ]

    # Act
    rows = top_path_groups(items, path_key="file_path", weight_key="score")

    # Assert
    assert rows[0]["area"] == "app"
    assert rows[0]["items"] == 2
    assert rows[0]["average_score"] == "75%"
    assert len(rows) == 10


def test_top_path_groups_handles_unknown_and_windows_paths():
    # Arrange
    items = [
        {"file_path": None, "score": None},
        {"file_path": "src\\main.py", "score": 0.2},
    ]

    # Act
    rows = top_path_groups(items, path_key="file_path", weight_key="score")

    # Assert
    assert {row["area"] for row in rows} == {"unknown", "src"}


def test_defect_insights_uses_status_notes_when_section_not_ready():
    # Arrange
    section = ReportSection(status="Failed", notes=["prediction failed"])

    # Act
    insights = defect_insights(section=section, probability_bands={}, top_directories=[])

    # Assert
    assert insights == ["prediction failed"]


def test_defect_insights_ready_section_reports_counts_average_and_top_directory():
    # Arrange
    section = ReportSection(status="Ready", summary={"average_defect_probability": 0.42})
    probability_bands = {"Very High": 1, "High": 2}
    top_directories = [{"area": "app"}]

    # Act
    insights = defect_insights(section=section, probability_bands=probability_bands, top_directories=top_directories)

    # Assert
    assert insights == [
        "3 files are in high or very high probability bands.",
        "The average predicted defect probability is 42%.",
        "The most concentrated area is app.",
    ]


def test_defect_insights_non_ready_without_notes_uses_status_summary():
    # Arrange
    section = ReportSection(status="In Progress")

    # Act
    insights = defect_insights(section=section, probability_bands={}, top_directories=[])

    # Assert
    assert insights == [
        "The analysis is still running; this report will become more useful after it completes."
    ]


def test_summary_bullets_falls_back_when_empty():
    # Arrange
    summary = {}

    # Act
    bullets = summary_bullets(summary)

    # Assert
    assert bullets == ["No completed analysis data is available yet."]


def test_summary_bullets_includes_risk_and_skips_empty_values():
    # Arrange
    summary = {
        "overall_risk_level": "High",
        "status": "Ready",
        "empty": "",
        "count": 3,
        "ratio": 0.25,
    }

    # Act
    bullets = summary_bullets(summary)

    # Assert
    assert bullets == [
        "Overall risk level is High.",
        "Count: 3.",
        "Ratio: 0.25.",
    ]


def test_summary_bullets_limits_to_five_items():
    # Arrange
    summary = {
        "overall_risk_level": "Low",
        "a": 1,
        "b": 2,
        "c": 3,
        "d": 4,
        "e": 5,
        "f": 6,
    }

    # Act
    bullets = summary_bullets(summary)

    # Assert
    assert len(bullets) == 5
    assert bullets[-1] == "D: 4."


def test_sca_overall_risk_maps_severity_counts():
    # Arrange
    cases = [
        ({"error": 1}, "Ready", "High"),
        ({"critical": 1}, "Ready", "High"),
        ({"high": 1}, "Ready", "High"),
        ({"warning": 1}, "Ready", "Medium"),
        ({"medium": 1}, "Ready", "Medium"),
        ({"note": 1}, "Ready", "Low"),
        ({}, "Ready", "Low"),
        ({"error": 1}, "In Progress", "Unavailable"),
    ]

    # Act / Assert
    for severity_counts, status, expected in cases:
        assert sca_overall_risk(severity_counts, status) == expected


def test_files_with_most_issues_sorts_by_occurrences_then_severity():
    # Arrange
    issues = [
        {"file": "a.py", "severity": "warning", "occurrences": 1},
        {"file": "b.py", "severity": "error", "occurrences": 3},
        {"file": "a.py", "severity": "error", "occurrences": 1},
    ]

    # Act
    files = files_with_most_issues(issues)

    # Assert
    assert files[0]["file_path"] == "b.py"
    assert files[0]["issues"] == 3
    assert severity_rank(files[0]["highest_severity"]) >= severity_rank("warning")


def test_files_with_most_issues_uses_file_path_fallback_and_unknown_path():
    # Arrange
    issues = [
        {"file_path": "from_file_path.py", "severity": "note"},
        {"severity": "warning"},
    ]

    # Act
    files = files_with_most_issues(issues)

    # Assert
    assert {item["file_path"] for item in files} == {"from_file_path.py", "unknown"}


def test_files_with_most_issues_handles_empty_list():
    # Arrange
    issues = []

    # Act
    files = files_with_most_issues(issues)

    # Assert
    assert files == []


def test_severity_rank_handles_known_and_unknown_values():
    # Arrange
    cases = [
        ("high", "error"),
        ("none", 1),
        ("unexpected", 0),
        (None, 0),
    ]

    # Act / Assert
    assert severity_rank("critical") > severity_rank("warning")
    for value, expected in cases:
        if isinstance(expected, str):
            assert severity_rank(value) == severity_rank(expected)
        else:
            assert severity_rank(value) == expected
