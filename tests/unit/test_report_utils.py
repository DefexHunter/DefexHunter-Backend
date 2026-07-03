from app.modules.reports import utils


def test_defect_overall_risk_uses_ratio_and_highest_probability():
    assert utils.defect_overall_risk(0.50, [0.1, 0.2]) == "High"
    assert utils.defect_overall_risk(0.10, [0.81]) == "High"
    assert utils.defect_overall_risk(0.25, [0.2, 0.3]) == "Medium"
    assert utils.defect_overall_risk(0.10, [0.2]) == "Low"
    assert utils.defect_overall_risk(0.0, []) == "Unavailable"


def test_count_probability_bands_groups_prediction_probabilities():
    counts = utils.count_probability_bands(
        [
            {"defect_probability": 0.8},
            {"defect_probability": 0.5},
            {"defect_probability": 0.25},
            {"defect_probability": 0.1},
        ]
    )

    assert counts == {"Very High": 1, "High": 1, "Medium": 1, "Low": 1}


def test_files_with_most_issues_sorts_by_issue_count_then_severity():
    rows = utils.files_with_most_issues(
        [
            {"file": "src/a.py", "severity": "warning"},
            {"file": "src/a.py", "severity": "error"},
            {"file": "src/b.py", "severity": "error"},
        ]
    )

    assert rows[0] == {
        "file_path": "src/a.py",
        "issues": 2,
        "highest_severity": "error",
    }


def test_normalize_path_handles_windows_and_relative_paths():
    assert utils.normalize_path(".\\Src\\App.py") == "src/app.py"
