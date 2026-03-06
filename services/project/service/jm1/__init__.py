"""
JM1 Metrics Extraction Module

Extracts all 21 JM1 defect-prediction metrics at both function-level and file-level
for any programming language, using Lizard (function detection + CCN), Pygments
(tokenization for Halstead + LOC classification), and optional CodeQL queries
(for accurate essential/design complexity).

Metrics extracted:
    LOC_BLANK, BRANCH_COUNT, LOC_CODE_AND_COMMENT, LOC_COMMENTS,
    CYCLOMATIC_COMPLEXITY, DESIGN_COMPLEXITY, ESSENTIAL_COMPLEXITY,
    LOC_EXECUTABLE, HALSTEAD_CONTENT, HALSTEAD_DIFFICULTY, HALSTEAD_EFFORT,
    HALSTEAD_ERROR_EST, HALSTEAD_LENGTH, HALSTEAD_LEVEL, HALSTEAD_PROG_TIME,
    HALSTEAD_VOLUME, NUM_OPERANDS, NUM_OPERATORS, NUM_UNIQUE_OPERANDS,
    NUM_UNIQUE_OPERATORS, LOC_TOTAL

Supports parallelized extraction via ProcessPoolExecutor (file-level) and
ThreadPoolExecutor (per-file tool concurrency).
"""

from .function_extractor import extract_functions, FunctionInfo
from .loc_counter import classify_lines, LOCMetrics
from .halstead_calculator import compute_halstead, HalsteadMetrics
from .complexity_estimator import estimate_essential_complexity, estimate_design_complexity
from .aggregator import aggregate_file_metrics, aggregate_repo_summary, merge_with_pydriller, normalize_path
from .parallel import ParallelAnalyzer, analyze_single_file, FileResult
from .output_formatter import format_output, write_json, print_summary

__all__ = [
    "extract_functions", "FunctionInfo",
    "classify_lines", "LOCMetrics",
    "compute_halstead", "HalsteadMetrics",
    "estimate_essential_complexity", "estimate_design_complexity",
    "aggregate_file_metrics", "aggregate_repo_summary", "merge_with_pydriller", "normalize_path",
    "ParallelAnalyzer", "analyze_single_file", "FileResult",
    "format_output", "write_json", "print_summary",
]

