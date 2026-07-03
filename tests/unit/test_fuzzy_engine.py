from app.modules.fuzzy_logic.engine import (
    FuzzyRiskEngine,
    _classify,
    _five_number_stats,
)


def test_five_number_stats_returns_none_for_degenerate_distribution():
    assert _five_number_stats([25.0, 25.0, 25.0, 25.0]) is None


def test_five_number_stats_calculates_iqr_and_fences():
    stats = _five_number_stats([10.0, 20.0, 30.0, 40.0])

    assert stats is not None
    assert stats["q1"] == 17.5
    assert stats["q3"] == 32.5
    assert stats["iqr"] == 15.0
    assert stats["lower_inner"] == -5.0
    assert stats["upper_inner"] == 55.0


def test_classify_maps_boundary_values_to_expected_risk_levels():
    assert _classify(0.0)[0] == "VERY_LOW"
    assert _classify(25.0)[0] == "LOW"
    assert _classify(45.0)[0] == "MEDIUM"
    assert _classify(65.0)[0] == "HIGH"
    assert _classify(85.0)[0] == "VERY_HIGH"


def test_assess_project_empty_result_is_very_low_with_zero_files():
    engine = FuzzyRiskEngine([])

    summary = engine.assess_project([])

    assert summary["overall_risk_level"] == "VERY_LOW"
    assert summary["overall_risk_score"] == 0.0
    assert summary["total_files"] == 0
    assert summary["outlier_count"] == 0


def test_assess_project_aggregates_file_counts_and_outliers():
    engine = FuzzyRiskEngine([])
    file_results = [
        {"risk_score": 20.0, "risk_level": "VERY_LOW", "outlier_info": {"is_outlier": False}},
        {"risk_score": 70.0, "risk_level": "HIGH", "outlier_info": {"is_outlier": True}},
    ]

    summary = engine.assess_project(file_results)

    assert summary["overall_risk_score"] == 45.0
    assert summary["overall_risk_level"] == "MEDIUM"
    assert summary["very_low_risk_count"] == 1
    assert summary["high_risk_count"] == 1
    assert summary["outlier_count"] == 1
    assert summary["total_files"] == 2
