from app.modules.fuzzy_logic.engine import (
    FuzzyRiskEngine,
    _check_outliers,
    _classify,
    _five_number_stats,
)


def test_classify_risk_threshold_boundaries_and_out_of_range_values():
    # Arrange
    cases = [
        (-1.0, ("VERY_LOW", 0.90)),
        (19.99, ("VERY_LOW", 0.90)),
        (20.0, ("LOW", 0.85)),
        (40.0, ("MEDIUM", 0.80)),
        (60.0, ("HIGH", 0.85)),
        (80.0, ("VERY_HIGH", 0.90)),
        (101.0, ("VERY_HIGH", 0.90)),
    ]

    # Act / Assert
    for value, expected in cases:
        assert _classify(value) == expected


def test_five_number_stats_returns_none_for_degenerate_distribution():
    # Arrange
    values = [5.0, 5.0, 5.0, 5.0]

    # Act
    stats = _five_number_stats(values)

    # Assert
    assert stats is None


def test_five_number_stats_handles_empty_input_as_degenerate_distribution():
    # Arrange
    values = []

    # Act
    stats = _five_number_stats(values)

    # Assert
    assert stats is None


def test_five_number_stats_computes_inner_and_outer_fences():
    # Arrange
    values = [0.0, 10.0, 20.0, 30.0]

    # Act
    stats = _five_number_stats(values)

    # Assert
    assert stats is not None
    assert stats["q1"] == 7.5
    assert stats["q3"] == 22.5
    assert stats["iqr"] == 15.0
    assert stats["lower_inner"] == -15.0
    assert stats["upper_inner"] == 45.0


def test_check_outliers_returns_negative_result_when_no_extreme_membership():
    # Arrange
    memberships = {
        "defect_prob": {"very_low": 0.0, "very_high": 0.0},
        "security": {"very_low": 0.0, "very_high": 0.0},
    }

    # Act
    result = _check_outliers(memberships)

    # Assert
    assert result == {
        "is_outlier": False,
        "outlier_type": None,
        "outlier_direction": None,
        "details": {},
    }


def test_check_outliers_reports_mild_low_outlier():
    # Arrange
    memberships = {"severity": {"very_low": 0.3, "very_high": 0.0}}

    # Act
    result = _check_outliers(memberships)

    # Assert
    assert result["is_outlier"] is True
    assert result["outlier_type"] == "mild"
    assert result["outlier_direction"] == "low"


def test_check_outliers_prefers_extreme_over_mild():
    # Arrange
    memberships = {
        "defect_prob": {"very_low": 0.2, "very_high": 0.0},
        "security": {"very_low": 0.0, "very_high": 1.0},
    }

    # Act
    result = _check_outliers(memberships)

    # Assert
    assert result["is_outlier"] is True
    assert result["outlier_type"] == "extreme"
    assert result["outlier_direction"] == "high"
    assert result["details"]["security"] == {
        "outlier_type": "extreme",
        "outlier_direction": "high",
    }


def test_engine_uses_adaptive_mode_when_enough_non_degenerate_samples():
    # Arrange
    file_values = [(0.1, 0.2, 0.3), (0.3, 0.4, 0.5), (0.5, 0.6, 0.7), (0.7, 0.8, 0.9)]

    # Act
    engine = FuzzyRiskEngine(file_values)

    # Assert
    assert engine.is_adaptive is True


def test_engine_uses_fallback_mode_for_too_few_or_degenerate_samples():
    # Arrange
    too_few_values = [(0.1, 0.2, 0.3)]
    degenerate_values = [(0.5, 0.5, 0.5)] * 4

    # Act
    too_few_engine = FuzzyRiskEngine(too_few_values, min_samples=4)
    degenerate_engine = FuzzyRiskEngine(degenerate_values)

    # Assert
    assert too_few_engine.is_adaptive is False
    assert degenerate_engine.is_adaptive is False


def test_assess_file_returns_score_level_memberships_and_outlier_info():
    # Arrange
    engine = FuzzyRiskEngine([], min_samples=10)

    # Act
    result = engine.assess_file(0.2, 0.3, 0.4)

    # Assert
    assert set(result) == {
        "risk_score",
        "risk_level",
        "confidence",
        "memberships",
        "outlier_info",
    }
    assert 0.0 <= result["risk_score"] <= 100.0
    assert result["risk_level"] in {"VERY_LOW", "LOW", "MEDIUM", "HIGH", "VERY_HIGH"}
    assert set(result["memberships"]) == {"defect_prob", "severity", "security"}


def test_assess_file_uses_weighted_fallback_when_fuzzy_compute_fails():
    # Arrange
    engine = FuzzyRiskEngine([], min_samples=10)

    class FailingSimulation:
        def __init__(self):
            self.input = {}
            self.output = {}

        def compute(self):
            raise RuntimeError("no rule fired")

    engine._sim = FailingSimulation()

    # Act
    result = engine.assess_file(2.0, 0.5, 0.25)

    # Assert
    assert result["risk_score"] == 67.5
    assert result["risk_level"] == "HIGH"


def test_assess_project_aggregates_counts_and_average_score():
    # Arrange
    engine = FuzzyRiskEngine([], min_samples=10)
    file_results = [
        {"risk_score": 10.0, "risk_level": "VERY_LOW", "outlier_info": {"is_outlier": False}},
        {"risk_score": 50.0, "risk_level": "MEDIUM", "outlier_info": {"is_outlier": True}},
        {"risk_score": 90.0, "risk_level": "VERY_HIGH", "outlier_info": {"is_outlier": False}},
    ]

    # Act
    summary = engine.assess_project(file_results)

    # Assert
    assert summary["overall_risk_score"] == 50.0
    assert summary["overall_risk_level"] == "MEDIUM"
    assert summary["very_low_risk_count"] == 1
    assert summary["medium_risk_count"] == 1
    assert summary["very_high_risk_count"] == 1
    assert summary["outlier_count"] == 1
    assert summary["total_files"] == 3


def test_assess_project_handles_empty_input():
    # Arrange
    engine = FuzzyRiskEngine([], min_samples=10)
    file_results = []

    # Act
    summary = engine.assess_project(file_results)

    # Assert
    assert summary["overall_risk_level"] == "VERY_LOW"
    assert summary["overall_risk_score"] == 0.0
    assert summary["total_files"] == 0
