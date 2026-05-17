"""
Output Formatter — JSON output builder for JM1 metrics.

Structures analysis results into a clean JSON format with:
    - metadata (repo info, timestamp, tool versions)
    - function_metrics (flat list of per-function JM1 records)
    - file_metrics (per-file aggregated JM1 + optional process metrics)
    - summary (repo-level aggregate statistics)
"""

import json
import os
from datetime import datetime, timezone
from typing import List, Dict

from .parallel import FileResult


def format_output(
    results: List[FileResult],
    file_metrics: Dict[str, dict],
    summary: dict,
    source_dir: str,
    source_base: str = "",
) -> dict:
    """
    Format all analysis results into the final JSON structure.

    Args:
        results: Raw FileResult list from parallel analysis.
        file_metrics: Aggregated file-level metrics (may include PyDriller data).
        summary: Repo-level summary statistics.
        source_dir: Source directory that was analyzed.
        source_base: Base path for computing relative file paths.

    Returns:
        Complete output dictionary ready for JSON serialization.
    """
    # Collect all function metrics from all files
    all_function_metrics = []
    for result in results:
        if result.error:
            continue
        for fm in result.function_metrics:
            # Add relative path for readability
            if source_base:
                try:
                    fm["relative_path"] = os.path.relpath(fm["file_path"], source_base)
                except ValueError:
                    fm["relative_path"] = fm["file_path"]
            all_function_metrics.append(fm)

    # Build file metrics with relative paths
    formatted_file_metrics = {}
    for fpath, metrics in file_metrics.items():
        rel_path = fpath
        if source_base:
            try:
                rel_path = os.path.relpath(fpath, source_base).replace("\\", "/")
            except ValueError:
                pass
        formatted_file_metrics[rel_path] = metrics

    output = {
        "metadata": {
            "source_directory": source_dir,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "tools": {
                "function_detection": "lizard",
                "tokenization": "pygments",
                "loc_classification": "pygments",
                "halstead_metrics": "pygments (custom calculator)",
                "complexity_estimation": "token-analysis (approximation)",
            },
            "metric_set": "JM1",
            "granularity": ["function", "file"],
        },
        "summary": summary,
        "function_metrics": all_function_metrics,
        "file_metrics": formatted_file_metrics,
    }

    return output


def write_json(output: dict, output_path: str, indent: int = 2) -> str:
    """
    Write the output dictionary to a JSON file.

    Args:
        output: The complete output dictionary.
        output_path: Path to the output JSON file.
        indent: JSON indentation level.

    Returns:
        Absolute path to the written file.
    """
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=indent, default=str, ensure_ascii=False)

    abs_path = os.path.abspath(output_path)
    size_kb = os.path.getsize(abs_path) / 1024
    n_funcs = len(output.get("function_metrics", []))
    n_files = len(output.get("file_metrics", {}))
    print(f"  Output written to: {abs_path} ({size_kb:.1f} KB, {n_funcs} functions, {n_files} files)")

    return abs_path


def print_summary(summary: dict, file_metrics: Dict[str, dict]) -> None:
    """Print a human-readable summary to console."""
    print("\n" + "=" * 70)
    print("  JM1 METRICS EXTRACTION — SUMMARY")
    print("=" * 70)

    print(f"\n  Files analyzed:          {summary.get('total_files_analyzed', 0)}")
    print(f"  Functions detected:      {summary.get('total_functions', 0)}")
    print(f"  Total LOC:               {summary.get('total_loc', 0)}")
    print(f"  Total Cycl. Complexity:  {summary.get('total_cyclomatic_complexity', 0)}")

    print(f"\n  --- Per-Function Averages ---")
    print(f"  Avg Complexity:          {summary.get('avg_complexity_per_function', 0)}")
    print(f"  Max Complexity:          {summary.get('max_complexity', 0)}")
    print(f"  Avg Halstead Volume:     {summary.get('avg_halstead_volume', 0)}")
    print(f"  Avg Halstead Difficulty: {summary.get('avg_halstead_difficulty', 0)}")
    print(f"  Avg Halstead Effort:     {summary.get('avg_halstead_effort', 0)}")
    print(f"  Avg Essential Compl.:    {summary.get('avg_essential_complexity', 0)}")
    print(f"  Avg Design Compl.:       {summary.get('avg_design_complexity', 0)}")

    print(f"\n  --- Halstead Totals ---")
    print(f"  Total Operators:         {summary.get('total_operators', 0)}")
    print(f"  Total Operands:          {summary.get('total_operands', 0)}")
    print(f"  Est. Total Bugs:         {summary.get('total_halstead_bugs', 0)}")

    # Top 5 most complex files
    if file_metrics:
        sorted_files = sorted(
            file_metrics.items(),
            key=lambda x: x[1].get("CYCLOMATIC_COMPLEXITY", 0),
            reverse=True,
        )[:5]
        print(f"\n  --- Top 5 Most Complex Files ---")
        for fpath, metrics in sorted_files:
            ccn = metrics.get("CYCLOMATIC_COMPLEXITY", 0)
            funcs = metrics.get("num_functions", 0)
            loc = metrics.get("LOC_TOTAL", 0)
            short_path = os.path.basename(fpath) if len(fpath) > 50 else fpath
            print(f"    {short_path}: CCN={ccn}, Functions={funcs}, LOC={loc}")

    print("\n" + "=" * 70 + "\n")

