"""
Aggregator — Merges analysis results and produces file-level rollups.

Combines function-level JM1 metrics into file-level and repo-level aggregates.
Optionally merges with PyDriller process metrics for a complete defect-prediction
feature set.
"""

import json
import math
import os
from typing import List, Dict

from .contract import EXTRA_STORED_METRICS, JM1_FEATURES, safe_div
from .parallel import FileResult


def aggregate_file_metrics(results: List[FileResult]) -> Dict[str, dict]:
    """
    Build a mapping of file_path -> aggregated JM1 metrics from analysis results.

    For files with functions: aggregates function-level metrics (sum LOC, sum/avg complexity).
    For files with no functions: uses file-level metrics directly.

    Args:
        results: List of FileResult objects from parallel analysis.

    Returns:
        Dict mapping normalized file paths to aggregated metric dicts.
    """
    file_metrics = {}

    for result in results:
        if result.error and result.error not in ("empty_file",):
            continue

        normalized_path = _normalize_path(result.file_path)

        if result.file_level_metrics:
            file_metrics[normalized_path] = result.file_level_metrics.copy()
        elif result.function_metrics:
            # Shouldn't happen (file_level_metrics is always built), but fallback
            file_metrics[normalized_path] = _aggregate_from_functions(
                result.file_path, result.function_metrics
            )

    return file_metrics


def aggregate_repo_summary(
    file_metrics: Dict[str, dict],
    all_function_metrics: List[dict],
) -> dict:
    """
    Compute repository-level aggregate statistics.

    Args:
        file_metrics: Dict of file_path -> file-level metrics.
        all_function_metrics: Flat list of all function-level metric dicts.

    Returns:
        Summary dict with totals, averages, and max values.
    """
    total_files = len(file_metrics)
    total_functions = len(all_function_metrics)

    if total_functions == 0:
        return {
            "total_files_analyzed": total_files,
            "total_functions": 0,
            "total_loc": sum(m.get("LOC_TOTAL", 0) for m in file_metrics.values()),
        }

    # Aggregate JM1 fields
    jm1_fields = EXTRA_STORED_METRICS + JM1_FEATURES

    # Function-level aggregates
    func_totals = {}
    func_maxes = {}
    for field_name in jm1_fields:
        values = [fm.get(field_name, 0) for fm in all_function_metrics]
        func_totals[field_name] = sum(values)
        func_maxes[field_name] = max(values) if values else 0

    # File-level totals
    file_totals = {}
    for field_name in jm1_fields:
        file_totals[field_name] = sum(
            m.get(field_name, 0) for m in file_metrics.values()
        )

    return {
        "total_files_analyzed": total_files,
        "total_functions": total_functions,
        "total_loc": file_totals.get("LOC_TOTAL", 0),
        "total_cyclomatic_complexity": file_totals.get("CYCLOMATIC_COMPLEXITY", 0),
        "avg_complexity_per_function": round(
            func_totals["CYCLOMATIC_COMPLEXITY"] / total_functions, 2
        ),
        "max_complexity": func_maxes.get("CYCLOMATIC_COMPLEXITY", 0),
        "avg_halstead_volume": round(
            func_totals["HALSTEAD_VOLUME"] / total_functions, 2
        ),
        "avg_halstead_difficulty": round(
            func_totals["HALSTEAD_DIFFICULTY"] / total_functions, 2
        ),
        "avg_halstead_effort": round(
            func_totals["HALSTEAD_EFFORT"] / total_functions, 2
        ),
        "avg_essential_complexity": round(
            func_totals["ESSENTIAL_COMPLEXITY"] / total_functions, 2
        ),
        "avg_design_complexity": round(
            func_totals["DESIGN_COMPLEXITY"] / total_functions, 2
        ),
        "total_halstead_bugs": round(func_totals["HALSTEAD_ERROR_EST"], 4),
        "total_operands": func_totals.get("NUM_OPERANDS", 0),
        "total_operators": func_totals.get("NUM_OPERATORS", 0),
    }


def merge_with_pydriller(
    file_metrics: Dict[str, dict],
    pydriller_path: str,
    source_base: str = "",
) -> Dict[str, dict]:
    """
    Merge JM1 file-level metrics with PyDriller process metrics.

    Matches files by normalized relative paths. PyDriller metrics are appended
    under a 'process_metrics' key in each file's metric dict.

    Args:
        file_metrics: Dict of file_path -> JM1 metrics.
        pydriller_path: Path to PyDriller metrics.json file.
        source_base: Base directory to compute relative paths from.

    Returns:
        Updated file_metrics dict with merged process metrics.
    """
    try:
        with open(pydriller_path, "r", encoding="utf-8") as f:
            pydriller_data = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        print(f"Warning: Could not load PyDriller data from {pydriller_path}: {e}")
        return file_metrics

    pd_file_metrics = pydriller_data.get("file_metrics", {})

    # Build a lookup by normalized paths
    pd_lookup = {}
    for pd_path, pd_metrics in pd_file_metrics.items():
        normalized = _normalize_path(pd_path)
        pd_lookup[normalized] = pd_metrics

    # Merge
    matched = 0
    for jm1_path, jm1_metrics in file_metrics.items():
        # Try to find matching PyDriller entry
        # Normalize the JM1 path relative to source_base
        rel_path = jm1_path
        if source_base:
            try:
                rel_path = os.path.relpath(jm1_path, source_base)
            except ValueError:
                pass
        rel_normalized = _normalize_path(rel_path)

        pd_metrics = pd_lookup.get(rel_normalized)

        # Try partial matching if exact match fails
        if pd_metrics is None:
            for pd_key, pd_val in pd_lookup.items():
                if rel_normalized.endswith(pd_key) or pd_key.endswith(rel_normalized):
                    pd_metrics = pd_val
                    break

        if pd_metrics:
            jm1_metrics["process_metrics"] = {
                "code_churn": pd_metrics.get("code_churn", 0),
                "added_lines": pd_metrics.get("added_lines", 0),
                "deleted_lines": pd_metrics.get("deleted_lines", 0),
                "total_commits": pd_metrics.get("total_commits", 0),
                "recent_commits": pd_metrics.get("recent_commits", 0),
                "contributors": pd_metrics.get("contributors", 0),
                "days_since_last_modification": pd_metrics.get("days_since_last_modification", 0),
                "file_age_days": pd_metrics.get("file_age_days", 0),
                "recent_change_frequency_per_month": pd_metrics.get("recent_change_frequency_per_month", 0),
            }
            matched += 1

    print(f"  PyDriller merge: matched {matched}/{len(file_metrics)} files")
    return file_metrics


def _aggregate_from_functions(filepath: str, func_metrics: List[dict]) -> dict:
    """Aggregate function-level metrics into file-level metrics."""
    if not func_metrics:
        return {"file_path": filepath, "num_functions": 0}

    jm1_sum_fields = [
        "LOC_BLANK", "LOC_CODE_AND_COMMENT", "LOC_COMMENTS",
        "LOC_EXECUTABLE", "LOC_TOTAL", "NUM_OPERANDS", "NUM_OPERATORS",
        "CALL_PAIRS", "CONDITION_COUNT", "DECISION_COUNT", "EDGE_COUNT",
        "MODIFIED_CONDITION_COUNT", "MULTIPLE_CONDITION_COUNT", "NODE_COUNT",
        "NUMBER_OF_LINES", "PARAMETER_COUNT",
    ]

    result = {"file_path": filepath, "num_functions": len(func_metrics)}

    # Sum fields
    for field_name in jm1_sum_fields:
        result[field_name] = sum(fm.get(field_name, 0) for fm in func_metrics)

    # Complexity: sum across functions
    result["CYCLOMATIC_COMPLEXITY"] = sum(fm.get("CYCLOMATIC_COMPLEXITY", 0) for fm in func_metrics)
    result["ESSENTIAL_COMPLEXITY"] = sum(fm.get("ESSENTIAL_COMPLEXITY", 0) for fm in func_metrics)
    result["DESIGN_COMPLEXITY"] = sum(fm.get("DESIGN_COMPLEXITY", 0) for fm in func_metrics)
    result["BRANCH_COUNT"] = sum(fm.get("BRANCH_COUNT", 0) for fm in func_metrics)
    result["CYCLOMATIC_DENSITY"] = round(
        safe_div(result["CYCLOMATIC_COMPLEXITY"], result["LOC_EXECUTABLE"]), 6
    )
    result["DESIGN_DENSITY"] = round(
        safe_div(result["DESIGN_COMPLEXITY"], result["CYCLOMATIC_COMPLEXITY"]), 6
    )
    result["ESSENTIAL_DENSITY"] = round(
        safe_div(result["ESSENTIAL_COMPLEXITY"], result["CYCLOMATIC_COMPLEXITY"]), 6
    )
    result["MAINTENANCE_SEVERITY"] = result["ESSENTIAL_DENSITY"]
    result["NORMALIZED_CYLOMATIC_COMPLEXITY"] = round(
        safe_div(result["CYCLOMATIC_COMPLEXITY"], result["LOC_TOTAL"]), 6
    )
    result["PERCENT_COMMENTS"] = round(
        safe_div(result["LOC_COMMENTS"] + result["LOC_CODE_AND_COMMENT"], result["LOC_TOTAL"]) * 100.0,
        6,
    )

    # Halstead: sum primitives, recompute derived
    total_N1 = sum(fm.get("NUM_OPERATORS", 0) for fm in func_metrics)
    total_N2 = sum(fm.get("NUM_OPERANDS", 0) for fm in func_metrics)
    total_n1 = max(fm.get("NUM_UNIQUE_OPERATORS", 0) for fm in func_metrics)
    total_n2 = max(fm.get("NUM_UNIQUE_OPERANDS", 0) for fm in func_metrics)

    N = total_N1 + total_N2
    n = total_n1 + total_n2
    V = N * math.log2(n) if n > 1 else 0.0
    D = (total_n1 / 2.0) * (total_N2 / total_n2) if total_n2 > 0 else 0.0
    E = D * V
    L = 1.0 / D if D > 0 else 0.0

    result["NUM_UNIQUE_OPERATORS"] = total_n1
    result["NUM_UNIQUE_OPERANDS"] = total_n2
    result["HALSTEAD_LENGTH"] = N
    result["HALSTEAD_VOLUME"] = round(V, 2)
    result["HALSTEAD_DIFFICULTY"] = round(D, 2)
    result["HALSTEAD_EFFORT"] = round(E, 2)
    result["HALSTEAD_LEVEL"] = round(L, 6)
    result["HALSTEAD_CONTENT"] = round(L * V, 2)
    result["HALSTEAD_PROG_TIME"] = round(E / 18.0, 2)
    result["HALSTEAD_ERROR_EST"] = round(V / 3000.0, 6)

    return result


def normalize_path(filepath: str) -> str:
    """Normalize a file path for consistent matching."""
    return filepath.replace("\\", "/").strip("/").lower()


# Keep private alias for internal callers
_normalize_path = normalize_path

