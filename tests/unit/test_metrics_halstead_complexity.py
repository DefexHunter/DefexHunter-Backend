from pygments.lexers import get_lexer_by_name


def test_compute_halstead_counts_operators_and_operands_for_python():
    from app.modules.metrics.jm1.halstead_calculator import compute_halstead

    source = "def add(a, b):\n    return a + b\n"
    metrics = compute_halstead(source, get_lexer_by_name("python")).to_dict()

    assert metrics["HALSTEAD_LENGTH"] > 0
    assert metrics["NUM_OPERATORS"] > 0
    assert metrics["NUM_OPERANDS"] > 0
    assert metrics["NUM_UNIQUE_OPERATORS"] > 0
    assert metrics["NUM_UNIQUE_OPERANDS"] > 0
    assert metrics["HALSTEAD_VOLUME"] > 0


def test_compute_halstead_for_range_uses_precomputed_token_lines():
    from app.modules.metrics.jm1.halstead_calculator import (
        compute_halstead_for_range,
        tokenize_source,
    )

    source = "x = 1\n\ndef add(a, b):\n    return a + b\n"
    tokens = tokenize_source(source, get_lexer_by_name("python"))

    full = compute_halstead_for_range(tokens, 1, 4).to_dict()
    function_only = compute_halstead_for_range(tokens, 3, 4).to_dict()

    assert full["HALSTEAD_LENGTH"] > function_only["HALSTEAD_LENGTH"]
    assert function_only["HALSTEAD_LENGTH"] > 0


def test_compute_branch_count_uses_cyclomatic_complexity():
    from app.modules.metrics.jm1.complexity_estimator import compute_branch_count

    assert compute_branch_count(1) == 0
    assert compute_branch_count(4) == 6


def test_estimate_essential_complexity_counts_multiple_returns_but_clamps():
    from app.modules.metrics.jm1.complexity_estimator import estimate_essential_complexity

    source = "def f(x):\n    if x:\n        return 1\n    return 0\n"

    assert estimate_essential_complexity(
        source,
        get_lexer_by_name("python"),
        cyclomatic_complexity=2,
        language="python",
    ) == 2


def test_estimate_design_complexity_counts_call_bearing_decisions():
    from app.modules.metrics.jm1.complexity_estimator import estimate_design_complexity

    source = "def f(x):\n    if x:\n        helper()\n    return x\n"

    assert estimate_design_complexity(
        source,
        get_lexer_by_name("python"),
        cyclomatic_complexity=3,
        language="python",
    ) == 2


def test_merge_codeql_complexity_overrides_estimates_by_file_and_function():
    from app.modules.metrics.jm1.complexity_estimator import merge_codeql_complexity

    metrics = {
        "file_path": "src/app.py",
        "function_name": "run",
        "ESSENTIAL_COMPLEXITY": 1,
        "DESIGN_COMPLEXITY": 1,
    }

    updated = merge_codeql_complexity(
        metrics,
        {"src/app.py:run": {"essential_complexity": 4, "design_complexity": 3}},
    )

    assert updated["ESSENTIAL_COMPLEXITY"] == 4
    assert updated["DESIGN_COMPLEXITY"] == 3
