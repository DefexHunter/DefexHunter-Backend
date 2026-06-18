"""JM1 metric contract shared by extraction and prediction."""

from __future__ import annotations

import re


JM1_FEATURES = [
    "BRANCH_COUNT",
    "CALL_PAIRS",
    "CONDITION_COUNT",
    "CYCLOMATIC_COMPLEXITY",
    "CYCLOMATIC_DENSITY",
    "DECISION_COUNT",
    "DESIGN_COMPLEXITY",
    "DESIGN_DENSITY",
    "EDGE_COUNT",
    "ESSENTIAL_COMPLEXITY",
    "ESSENTIAL_DENSITY",
    "HALSTEAD_CONTENT",
    "HALSTEAD_DIFFICULTY",
    "HALSTEAD_EFFORT",
    "HALSTEAD_ERROR_EST",
    "HALSTEAD_LENGTH",
    "HALSTEAD_LEVEL",
    "HALSTEAD_PROG_TIME",
    "HALSTEAD_VOLUME",
    "LOC_CODE_AND_COMMENT",
    "LOC_COMMENTS",
    "LOC_EXECUTABLE",
    "LOC_TOTAL",
    "MAINTENANCE_SEVERITY",
    "MODIFIED_CONDITION_COUNT",
    "MULTIPLE_CONDITION_COUNT",
    "NODE_COUNT",
    "NORMALIZED_CYLOMATIC_COMPLEXITY",
    "NUMBER_OF_LINES",
    "NUM_OPERANDS",
    "NUM_OPERATORS",
    "NUM_UNIQUE_OPERANDS",
    "NUM_UNIQUE_OPERATORS",
    "PARAMETER_COUNT",
    "PERCENT_COMMENTS",
]

EXTRA_STORED_METRICS = ["LOC_BLANK"]

_DECISION_RE = re.compile(
    r"\b(if|elif|elseif|elsif|for|while|case|catch|except|when|unless)\b|\?",
    re.IGNORECASE,
)
_BOOLEAN_OPERATOR_RE = re.compile(r"&&|\|\||\b(and|or)\b", re.IGNORECASE)
_CALL_RE = re.compile(r"\b(?!if\b|for\b|while\b|switch\b|catch\b|return\b|new\b)([A-Za-z_]\w*)\s*\(")


def safe_div(numerator: float | int, denominator: float | int) -> float:
    """Divide with a zero-safe fallback."""
    return float(numerator) / float(denominator) if denominator else 0.0


def build_jm1_contract_metrics(
    *,
    source: str,
    loc_code_and_comment: int,
    loc_comments: int,
    loc_executable: int,
    loc_total: int,
    cyclomatic_complexity: int,
    design_complexity: int,
    essential_complexity: int,
    parameter_count: int = 0,
    number_of_lines: int | None = None,
) -> dict[str, int | float]:
    """Compute deterministic derived and control-flow metrics for the JM1 contract."""
    decision_count = _count_decisions(source)
    condition_count = _count_conditions(source, decision_count)
    multiple_condition_count = _count_multiple_conditions(source)
    modified_condition_count = multiple_condition_count
    call_pairs = _count_call_pairs(source)

    node_count = loc_executable + decision_count + 1
    edge_count = max(0, node_count + cyclomatic_complexity - 2)
    physical_lines = number_of_lines if number_of_lines is not None else _physical_lines(source)

    return {
        "CALL_PAIRS": call_pairs,
        "CONDITION_COUNT": condition_count,
        "CYCLOMATIC_DENSITY": round(safe_div(cyclomatic_complexity, loc_executable), 6),
        "DECISION_COUNT": decision_count,
        "DESIGN_DENSITY": round(safe_div(design_complexity, cyclomatic_complexity), 6),
        "EDGE_COUNT": edge_count,
        "ESSENTIAL_DENSITY": round(safe_div(essential_complexity, cyclomatic_complexity), 6),
        "MAINTENANCE_SEVERITY": round(safe_div(essential_complexity, cyclomatic_complexity), 6),
        "MODIFIED_CONDITION_COUNT": modified_condition_count,
        "MULTIPLE_CONDITION_COUNT": multiple_condition_count,
        "NODE_COUNT": node_count,
        "NORMALIZED_CYLOMATIC_COMPLEXITY": round(safe_div(cyclomatic_complexity, loc_total), 6),
        "NUMBER_OF_LINES": physical_lines,
        "PARAMETER_COUNT": parameter_count,
        "PERCENT_COMMENTS": round(
            safe_div(loc_comments + loc_code_and_comment, loc_total) * 100.0,
            6,
        ),
    }


def _physical_lines(source: str) -> int:
    if not source:
        return 0
    return source.count("\n") + (0 if source.endswith("\n") else 1)


def _count_decisions(source: str) -> int:
    return len(_DECISION_RE.findall(source or ""))


def _count_conditions(source: str, decision_count: int) -> int:
    boolean_operator_count = len(_BOOLEAN_OPERATOR_RE.findall(source or ""))
    return decision_count + boolean_operator_count


def _count_multiple_conditions(source: str) -> int:
    count = 0
    for line in (source or "").splitlines():
        if _DECISION_RE.search(line) and _BOOLEAN_OPERATOR_RE.search(line):
            count += 1
    return count


def _count_call_pairs(source: str) -> int:
    return len(_CALL_RE.findall(source or ""))
