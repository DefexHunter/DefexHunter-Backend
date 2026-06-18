"""
Parallel Analyzer — Multi-level parallelization engine for JM1 metrics extraction.

Level 1: ProcessPoolExecutor for file-level parallelism (CPU-bound tokenization)
Level 2: ThreadPoolExecutor inside each process for per-file tool concurrency
Level 3: Parallel CodeQL subprocess execution (optional)

All analysis results are collected via as_completed() for progress streaming.
"""

import os
import time
import logging
from dataclasses import dataclass, field
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from typing import List, Dict, Optional

from .function_extractor import extract_functions, is_analyzable, FunctionInfo
from .loc_counter import classify_lines, get_lexer, LOCMetrics
from .halstead_calculator import (
    tokenize_source, compute_halstead, compute_halstead_for_range,
    HalsteadMetrics, TokenInfo,
)
from .complexity_estimator import (
    estimate_essential_complexity, estimate_design_complexity,
    compute_branch_count,
)
from .contract import build_jm1_contract_metrics

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures for results (must be pickle-safe for ProcessPoolExecutor)
# ---------------------------------------------------------------------------

@dataclass
class FunctionMetrics:
    """Complete JM1 metrics for a single function."""
    function_name: str
    long_name: str
    file_path: str
    start_line: int
    end_line: int

    # JM1 fields
    LOC_BLANK: int = 0
    BRANCH_COUNT: int = 0
    LOC_CODE_AND_COMMENT: int = 0
    LOC_COMMENTS: int = 0
    CYCLOMATIC_COMPLEXITY: int = 0
    DESIGN_COMPLEXITY: int = 0
    ESSENTIAL_COMPLEXITY: int = 0
    LOC_EXECUTABLE: int = 0
    HALSTEAD_CONTENT: float = 0.0
    HALSTEAD_DIFFICULTY: float = 0.0
    HALSTEAD_EFFORT: float = 0.0
    HALSTEAD_ERROR_EST: float = 0.0
    HALSTEAD_LENGTH: int = 0
    HALSTEAD_LEVEL: float = 0.0
    HALSTEAD_PROG_TIME: float = 0.0
    HALSTEAD_VOLUME: float = 0.0
    NUM_OPERANDS: int = 0
    NUM_OPERATORS: int = 0
    NUM_UNIQUE_OPERANDS: int = 0
    NUM_UNIQUE_OPERATORS: int = 0
    LOC_TOTAL: int = 0
    CALL_PAIRS: int = 0
    CONDITION_COUNT: int = 0
    CYCLOMATIC_DENSITY: float = 0.0
    DECISION_COUNT: int = 0
    DESIGN_DENSITY: float = 0.0
    EDGE_COUNT: int = 0
    ESSENTIAL_DENSITY: float = 0.0
    MAINTENANCE_SEVERITY: float = 0.0
    MODIFIED_CONDITION_COUNT: int = 0
    MULTIPLE_CONDITION_COUNT: int = 0
    NODE_COUNT: int = 0
    NORMALIZED_CYLOMATIC_COMPLEXITY: float = 0.0
    NUMBER_OF_LINES: int = 0
    PARAMETER_COUNT: int = 0
    PERCENT_COMMENTS: float = 0.0

    def to_dict(self) -> dict:
        return {
            "function_name": self.function_name,
            "long_name": self.long_name,
            "file_path": self.file_path,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "LOC_BLANK": self.LOC_BLANK,
            "BRANCH_COUNT": self.BRANCH_COUNT,
            "LOC_CODE_AND_COMMENT": self.LOC_CODE_AND_COMMENT,
            "LOC_COMMENTS": self.LOC_COMMENTS,
            "CYCLOMATIC_COMPLEXITY": self.CYCLOMATIC_COMPLEXITY,
            "DESIGN_COMPLEXITY": self.DESIGN_COMPLEXITY,
            "ESSENTIAL_COMPLEXITY": self.ESSENTIAL_COMPLEXITY,
            "LOC_EXECUTABLE": self.LOC_EXECUTABLE,
            "HALSTEAD_CONTENT": round(self.HALSTEAD_CONTENT, 2),
            "HALSTEAD_DIFFICULTY": round(self.HALSTEAD_DIFFICULTY, 2),
            "HALSTEAD_EFFORT": round(self.HALSTEAD_EFFORT, 2),
            "HALSTEAD_ERROR_EST": round(self.HALSTEAD_ERROR_EST, 6),
            "HALSTEAD_LENGTH": self.HALSTEAD_LENGTH,
            "HALSTEAD_LEVEL": round(self.HALSTEAD_LEVEL, 6),
            "HALSTEAD_PROG_TIME": round(self.HALSTEAD_PROG_TIME, 2),
            "HALSTEAD_VOLUME": round(self.HALSTEAD_VOLUME, 2),
            "NUM_OPERANDS": self.NUM_OPERANDS,
            "NUM_OPERATORS": self.NUM_OPERATORS,
            "NUM_UNIQUE_OPERANDS": self.NUM_UNIQUE_OPERANDS,
            "NUM_UNIQUE_OPERATORS": self.NUM_UNIQUE_OPERATORS,
            "LOC_TOTAL": self.LOC_TOTAL,
            "CALL_PAIRS": self.CALL_PAIRS,
            "CONDITION_COUNT": self.CONDITION_COUNT,
            "CYCLOMATIC_DENSITY": round(self.CYCLOMATIC_DENSITY, 6),
            "DECISION_COUNT": self.DECISION_COUNT,
            "DESIGN_DENSITY": round(self.DESIGN_DENSITY, 6),
            "EDGE_COUNT": self.EDGE_COUNT,
            "ESSENTIAL_DENSITY": round(self.ESSENTIAL_DENSITY, 6),
            "MAINTENANCE_SEVERITY": round(self.MAINTENANCE_SEVERITY, 6),
            "MODIFIED_CONDITION_COUNT": self.MODIFIED_CONDITION_COUNT,
            "MULTIPLE_CONDITION_COUNT": self.MULTIPLE_CONDITION_COUNT,
            "NODE_COUNT": self.NODE_COUNT,
            "NORMALIZED_CYLOMATIC_COMPLEXITY": round(
                self.NORMALIZED_CYLOMATIC_COMPLEXITY, 6
            ),
            "NUMBER_OF_LINES": self.NUMBER_OF_LINES,
            "PARAMETER_COUNT": self.PARAMETER_COUNT,
            "PERCENT_COMMENTS": round(self.PERCENT_COMMENTS, 6),
        }


@dataclass
class FileResult:
    """Complete analysis result for a single file."""
    file_path: str
    language: str
    function_metrics: List[dict] = field(default_factory=list)
    file_level_metrics: dict = field(default_factory=dict)
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# Single-file analysis (runs inside a worker process)
# ---------------------------------------------------------------------------

def analyze_single_file(filepath: str) -> FileResult:
    """
    Analyze a single source file and extract all JM1 metrics.

    This function is designed to be called by ProcessPoolExecutor.
    It reads the file once, then runs Lizard + Pygments analysis concurrently
    using a ThreadPoolExecutor for the independent sub-tasks.

    Args:
        filepath: Absolute path to the source file.

    Returns:
        FileResult with both function-level and file-level metrics.
    """
    result = FileResult(file_path=filepath, language="")

    if not is_analyzable(filepath):
        result.error = "unsupported_file_type"
        return result

    # Step 1: Read file once
    try:
        with open(filepath, "r", encoding="utf-8", errors="replace") as f:
            source = f.read()
    except (OSError, IOError) as e:
        result.error = f"read_error: {e}"
        return result

    if not source.strip():
        result.error = "empty_file"
        return result

    # Step 2: Get lexer once (reused by all tools)
    lexer = get_lexer(filepath, source)

    # Step 3: Run independent analyses concurrently via ThreadPoolExecutor
    # Task A: Lizard function extraction (returns function list)
    # Task B: File-level LOC classification
    # Task C: File-level tokenization for Halstead
    with ThreadPoolExecutor(max_workers=3) as executor:
        future_functions = executor.submit(extract_functions, filepath, source)
        future_loc = executor.submit(classify_lines, source, lexer, filepath)
        future_tokens = executor.submit(tokenize_source, source, lexer)

    functions: List[FunctionInfo] = future_functions.result()
    file_loc: LOCMetrics = future_loc.result()
    file_tokens: List[TokenInfo] = future_tokens.result()

    # Step 4: Compute file-level Halstead from pre-computed tokens
    file_halstead = compute_halstead(source, lexer, precomputed_tokens=file_tokens)

    # Detect language from the first function or from extension
    lang = functions[0].language if functions else _detect_lang_from_ext(filepath)
    result.language = lang

    # Step 5: For each function, compute function-level metrics
    # Uses token slicing (no re-tokenization) and lexer reuse
    func_metrics_list = []
    for func in functions:
        fm = _compute_function_metrics(func, lexer, file_tokens)
        func_metrics_list.append(fm.to_dict())

    result.function_metrics = func_metrics_list

    # Step 6: File-level aggregated metrics
    result.file_level_metrics = _build_file_level_metrics(
        filepath, source, file_loc, file_halstead, functions, func_metrics_list
    )

    return result


def _compute_function_metrics(
    func: FunctionInfo,
    lexer,
    file_tokens: List[TokenInfo],
) -> FunctionMetrics:
    """Compute the complete JM1 metric contract for a single function."""

    # LOC via Pygments on function source
    func_loc = classify_lines(func.source_code, lexer, func.file_path)

    # Halstead via token slicing (no re-tokenization)
    func_halstead = compute_halstead_for_range(
        file_tokens, func.start_line, func.end_line
    )

    # Complexity estimates
    ccn = func.cyclomatic_complexity
    ev = estimate_essential_complexity(func.source_code, lexer, ccn, func.language)
    iv = estimate_design_complexity(func.source_code, lexer, ccn, func.language)
    branch = compute_branch_count(ccn)

    contract_metrics = build_jm1_contract_metrics(
        source=func.source_code,
        loc_code_and_comment=func_loc.loc_code_and_comment,
        loc_comments=func_loc.loc_comments,
        loc_executable=func_loc.loc_executable,
        loc_total=func_loc.loc_total,
        cyclomatic_complexity=ccn,
        design_complexity=iv,
        essential_complexity=ev,
        parameter_count=func.parameter_count,
        number_of_lines=len(func.source_code.splitlines()),
    )

    return FunctionMetrics(
        function_name=func.name,
        long_name=func.long_name,
        file_path=func.file_path,
        start_line=func.start_line,
        end_line=func.end_line,
        LOC_BLANK=func_loc.loc_blank,
        BRANCH_COUNT=branch,
        LOC_CODE_AND_COMMENT=func_loc.loc_code_and_comment,
        LOC_COMMENTS=func_loc.loc_comments,
        CYCLOMATIC_COMPLEXITY=ccn,
        DESIGN_COMPLEXITY=iv,
        ESSENTIAL_COMPLEXITY=ev,
        LOC_EXECUTABLE=func_loc.loc_executable,
        HALSTEAD_CONTENT=func_halstead.halstead_content,
        HALSTEAD_DIFFICULTY=func_halstead.halstead_difficulty,
        HALSTEAD_EFFORT=func_halstead.halstead_effort,
        HALSTEAD_ERROR_EST=func_halstead.halstead_error_est,
        HALSTEAD_LENGTH=func_halstead.halstead_length,
        HALSTEAD_LEVEL=func_halstead.halstead_level,
        HALSTEAD_PROG_TIME=func_halstead.halstead_prog_time,
        HALSTEAD_VOLUME=func_halstead.halstead_volume,
        NUM_OPERANDS=func_halstead.num_operands,
        NUM_OPERATORS=func_halstead.num_operators,
        NUM_UNIQUE_OPERANDS=func_halstead.num_unique_operands,
        NUM_UNIQUE_OPERATORS=func_halstead.num_unique_operators,
        LOC_TOTAL=func_loc.loc_total,
        CALL_PAIRS=contract_metrics["CALL_PAIRS"],
        CONDITION_COUNT=contract_metrics["CONDITION_COUNT"],
        CYCLOMATIC_DENSITY=contract_metrics["CYCLOMATIC_DENSITY"],
        DECISION_COUNT=contract_metrics["DECISION_COUNT"],
        DESIGN_DENSITY=contract_metrics["DESIGN_DENSITY"],
        EDGE_COUNT=contract_metrics["EDGE_COUNT"],
        ESSENTIAL_DENSITY=contract_metrics["ESSENTIAL_DENSITY"],
        MAINTENANCE_SEVERITY=contract_metrics["MAINTENANCE_SEVERITY"],
        MODIFIED_CONDITION_COUNT=contract_metrics["MODIFIED_CONDITION_COUNT"],
        MULTIPLE_CONDITION_COUNT=contract_metrics["MULTIPLE_CONDITION_COUNT"],
        NODE_COUNT=contract_metrics["NODE_COUNT"],
        NORMALIZED_CYLOMATIC_COMPLEXITY=contract_metrics["NORMALIZED_CYLOMATIC_COMPLEXITY"],
        NUMBER_OF_LINES=contract_metrics["NUMBER_OF_LINES"],
        PARAMETER_COUNT=contract_metrics["PARAMETER_COUNT"],
        PERCENT_COMMENTS=contract_metrics["PERCENT_COMMENTS"],
    )


def _build_file_level_metrics(
    filepath: str,
    source: str,
    file_loc: LOCMetrics,
    file_halstead: HalsteadMetrics,
    functions: List[FunctionInfo],
    func_metrics_list: List[dict],
) -> dict:
    """Build file-level aggregated JM1 metrics."""
    # Aggregate complexity: sum of all function complexities
    total_ccn = sum(f.cyclomatic_complexity for f in functions)
    total_ev = sum(fm.get("ESSENTIAL_COMPLEXITY", 1) for fm in func_metrics_list) if func_metrics_list else 1
    total_iv = sum(fm.get("DESIGN_COMPLEXITY", 1) for fm in func_metrics_list) if func_metrics_list else 1
    total_parameters = sum(f.parameter_count for f in functions)
    number_of_lines = len(source.splitlines())

    contract_metrics = build_jm1_contract_metrics(
        source=source,
        loc_code_and_comment=file_loc.loc_code_and_comment,
        loc_comments=file_loc.loc_comments,
        loc_executable=file_loc.loc_executable,
        loc_total=file_loc.loc_total,
        cyclomatic_complexity=total_ccn,
        design_complexity=total_iv,
        essential_complexity=total_ev,
        parameter_count=total_parameters,
        number_of_lines=number_of_lines,
    )

    return {
        "file_path": filepath,
        "num_functions": len(functions),
        "LOC_BLANK": file_loc.loc_blank,
        "BRANCH_COUNT": compute_branch_count(total_ccn),
        "LOC_CODE_AND_COMMENT": file_loc.loc_code_and_comment,
        "LOC_COMMENTS": file_loc.loc_comments,
        "CYCLOMATIC_COMPLEXITY": total_ccn,
        "DESIGN_COMPLEXITY": total_iv,
        "ESSENTIAL_COMPLEXITY": total_ev,
        "LOC_EXECUTABLE": file_loc.loc_executable,
        **file_halstead.to_dict(),
        "LOC_TOTAL": file_loc.loc_total,
        **contract_metrics,
        # Averages for file-level
        "avg_ccn_per_function": round(total_ccn / len(functions), 2) if functions else 0,
        "avg_halstead_volume_per_function": round(
            file_halstead.halstead_volume / len(functions), 2
        ) if functions else 0,
    }


def _detect_lang_from_ext(filepath: str) -> str:
    """Detect language from file extension."""
    ext = os.path.splitext(filepath.lower())[1]
    return {
        ".java": "java", ".py": "python", ".c": "c", ".h": "c",
        ".cpp": "cpp", ".cs": "csharp", ".js": "javascript",
        ".ts": "typescript", ".go": "go", ".rb": "ruby",
        ".swift": "swift", ".kt": "kotlin", ".rs": "rust",
    }.get(ext, "unknown")


# ---------------------------------------------------------------------------
# File discovery
# ---------------------------------------------------------------------------

def discover_source_files(
    source_dir: str,
    languages: Optional[List[str]] = None,
    skip_dirs: Optional[set] = None
) -> List[str]:
    """
    Walk a directory tree and collect all analyzable source files.

    Args:
        source_dir: Root directory to scan.
        languages: Optional list of language names to restrict to (e.g., ["java", "python"]).
        skip_dirs: Directory names to skip (defaults to common non-source dirs).

    Returns:
        List of absolute file paths.
    """
    if skip_dirs is None:
        skip_dirs = {
            ".git", ".svn", ".hg", "__pycache__", "node_modules",
            ".idea", ".vscode", "target", "build", "dist", "out",
            "bin", "obj", ".gradle", "venv", ".venv", ".tox",
            "codeql-db",
        }

    # Language extension filter
    lang_extensions = None
    if languages:
        lang_ext_map = {
            "java": {".java"}, "python": {".py"},
            "c": {".c", ".h"}, "cpp": {".cpp", ".cxx", ".cc", ".hpp", ".hxx"},
            "csharp": {".cs"}, "javascript": {".js", ".jsx"},
            "typescript": {".ts", ".tsx"}, "go": {".go"},
            "ruby": {".rb"}, "swift": {".swift"},
            "kotlin": {".kt", ".kts"}, "rust": {".rs"},
            "lua": {".lua"}, "php": {".php"}, "scala": {".scala"},
        }
        lang_extensions = set()
        for lang in languages:
            lang_extensions.update(lang_ext_map.get(lang.lower(), set()))

    files = []
    source_path = Path(source_dir).resolve()

    for root, dirs, filenames in os.walk(source_path):
        # Prune skipped directories in-place
        dirs[:] = [d for d in dirs if d not in skip_dirs]

        for fname in filenames:
            fpath = os.path.join(root, fname)
            _, ext = os.path.splitext(fname.lower())

            if lang_extensions and ext not in lang_extensions:
                continue

            if is_analyzable(fpath):
                files.append(fpath)

    return sorted(files)


# ---------------------------------------------------------------------------
# Parallel orchestrator
# ---------------------------------------------------------------------------

class ParallelAnalyzer:
    """
    Multi-level parallel JM1 metrics extraction engine.

    Level 1: Files are distributed across worker processes (ProcessPoolExecutor)
    Level 2: Inside each process, Lizard/LOC/Halstead run concurrently (ThreadPoolExecutor)
    Level 3: Optional CodeQL queries run as parallel subprocesses before file analysis

    Usage:
        analyzer = ParallelAnalyzer(workers=8)
        results = analyzer.analyze(source_dir="/path/to/source")
    """

    def __init__(
        self,
        workers: Optional[int] = None,
        chunk_size: int = None,
        languages: Optional[List[str]] = None,
        verbose: bool = False,
    ):
        self.workers = workers or min(os.cpu_count() or 4, 16)
        self.chunk_size = chunk_size or (self.workers * 4)
        self.languages = languages
        self.verbose = verbose

    def analyze(
        self,
        source_dir: str,
    ) -> List[FileResult]:
        """
        Run parallel analysis on all source files in a directory.

        Args:
            source_dir: Root directory to analyze.
            codeql_results: Optional pre-computed CodeQL complexity data.

        Returns:
            List of FileResult objects, one per file.
        """
        # Discover files
        files = discover_source_files(source_dir, self.languages)
        total = len(files)

        if total == 0:
            logger.warning(f"No analyzable source files found in {source_dir}")
            return []

        logger.info(f"Discovered {total} source files, analyzing with {self.workers} workers...")
        start_time = time.time()

        results: List[FileResult] = []
        completed = 0
        errors = 0

        # Use ProcessPoolExecutor for CPU-bound file analysis
        # Each worker runs analyze_single_file() which internally uses ThreadPoolExecutor
        # Files are submitted in batches of chunk_size to limit memory/FD pressure on
        # large repositories.
        with ProcessPoolExecutor(max_workers=self.workers) as executor:
            for chunk_start in range(0, total, self.chunk_size):
                chunk = files[chunk_start:chunk_start + self.chunk_size]
                future_to_file = {
                    executor.submit(analyze_single_file, fpath): fpath
                    for fpath in chunk
                }

                # Collect results as they complete (enables progress reporting)
                for future in as_completed(future_to_file):
                    filepath = future_to_file[future]
                    completed += 1

                    try:
                        file_result = future.result(timeout=120)
                        results.append(file_result)

                        if file_result.error:
                            errors += 1
                            if self.verbose:
                                logger.debug(f"[{completed}/{total}] Skipped: {filepath} ({file_result.error})")
                        elif self.verbose:
                            n_funcs = len(file_result.function_metrics)
                            logger.info(f"[{completed}/{total}] Analyzed: {filepath} ({n_funcs} functions)")
                    except Exception as e:
                        errors += 1
                        results.append(FileResult(
                            file_path=filepath,
                            language="unknown",
                            error=f"worker_error: {e}",
                        ))
                        logger.error(f"[{completed}/{total}] Failed: {filepath}: {e}")

                    # Progress bar for non-verbose mode
                    if not self.verbose and completed % max(1, total // 20) == 0:
                        pct = completed * 100 // total
                        elapsed = time.time() - start_time
                        rate = completed / elapsed if elapsed > 0 else 0
                        print(
                            f"\r  Progress: {pct}% ({completed}/{total}) "
                            f"| {rate:.1f} files/sec | {errors} errors",
                            end="", flush=True
                        )

        elapsed = time.time() - start_time
        rate = total / elapsed if elapsed > 0 else 0

        # Summary
        successful = sum(1 for r in results if r.error is None)
        total_functions = sum(len(r.function_metrics) for r in results)
        logger.info(
            f"Analysis complete: {successful}/{total} files, "
            f"{total_functions} functions, {elapsed:.1f}s ({rate:.1f} files/sec)"
        )

        return results

    def analyze_sequential(self, source_dir: str) -> List[FileResult]:
        """
        Sequential analysis mode (for debugging / --no-parallel).

        Same logic as analyze() but without ProcessPoolExecutor.
        """
        files = discover_source_files(source_dir, self.languages)
        total = len(files)

        if total == 0:
            return []

        logger.info(f"Sequential analysis of {total} files...")
        start_time = time.time()
        results = []

        for i, filepath in enumerate(files, 1):
            try:
                result = analyze_single_file(filepath)
                results.append(result)
            except Exception as e:
                results.append(FileResult(
                    file_path=filepath, language="unknown",
                    error=f"error: {e}"
                ))

            if i % max(1, total // 20) == 0:
                pct = i * 100 // total
                logger.debug("Progress: %d%% (%d/%d)", pct, i, total)

        elapsed = time.time() - start_time
        logger.info(f"Sequential analysis complete: {total} files in {elapsed:.1f}s")
        return results

