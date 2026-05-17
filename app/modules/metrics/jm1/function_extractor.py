"""
Function Extractor — Lizard wrapper for detecting functions and their boundaries.

Uses lizard.analyze_file() to detect functions in any supported language and
extract their source code, cyclomatic complexity, token count, and line ranges.
Designed to be pickle-safe for ProcessPoolExecutor.
"""

import os
from dataclasses import dataclass
from typing import List, Optional

import lizard


@dataclass
class FunctionInfo:
    """Extracted function metadata and source code."""
    name: str
    long_name: str
    file_path: str
    start_line: int          # 1-based inclusive
    end_line: int            # 1-based inclusive
    nloc: int                # lines of code (non-blank, non-comment)
    cyclomatic_complexity: int
    token_count: int
    parameter_count: int
    source_code: str = ""    # raw source text of the function
    language: str = ""


# Extensions that lizard can analyze
LIZARD_EXTENSIONS = {
    ".c", ".h", ".cpp", ".cxx", ".cc", ".hpp", ".hxx",
    ".java", ".cs", ".js", ".jsx", ".ts", ".tsx",
    ".py", ".rb", ".swift", ".go", ".kt", ".kts",
    ".m", ".mm",  # Objective-C
    ".rs", ".lua", ".php", ".scala",
    ".gd",  # GDScript
    ".pl", ".pm",  # Perl
}


def is_analyzable(filepath: str) -> bool:
    """Check if lizard can analyze this file type."""
    _, ext = os.path.splitext(filepath.lower())
    return ext in LIZARD_EXTENSIONS


def extract_functions(filepath: str, source: Optional[str] = None) -> List[FunctionInfo]:
    """
    Extract all functions from a source file using Lizard.

    Args:
        filepath: Path to the source file.
        source: Optional pre-read source code string. If None, file is read from disk.

    Returns:
        List of FunctionInfo objects with source code slices attached.
    """
    if not is_analyzable(filepath):
        return []

    # Read source once if not provided
    if source is None:
        try:
            with open(filepath, "r", encoding="utf-8", errors="replace") as f:
                source = f.read()
        except (OSError, IOError):
            return []

    lines = source.splitlines(keepends=True)

    # Use lizard to analyze — can accept source string via analyze_file.analyze_source_code
    try:
        result = lizard.analyze_file.analyze_source_code(filepath, source)
    except Exception:
        # Fallback: write-then-read is not needed since we have the API
        try:
            result = lizard.analyze_file(filepath)
        except Exception:
            return []

    functions: List[FunctionInfo] = []

    for func in result.function_list:
        start = func.start_line  # 1-based
        end = func.end_line      # 1-based

        # Clamp to valid range
        start = max(1, start)
        end = min(len(lines), end)

        # Extract function source code slice
        func_source = "".join(lines[start - 1: end])

        info = FunctionInfo(
            name=func.name,
            long_name=func.long_name,
            file_path=filepath,
            start_line=start,
            end_line=end,
            nloc=func.nloc,
            cyclomatic_complexity=func.cyclomatic_complexity,
            token_count=func.token_count,
            parameter_count=func.parameter_count,
            source_code=func_source,
            language=_detect_language(filepath),
        )
        functions.append(info)

    return functions


def extract_functions_from_source(filename: str, source: str) -> List[FunctionInfo]:
    """
    Extract functions from a source code string (not a file on disk).

    Args:
        filename: Filename used to identify the language (e.g., "test.java").
        source: The source code string.

    Returns:
        List of FunctionInfo objects.
    """
    return extract_functions(filename, source=source)


def _detect_language(filepath: str) -> str:
    """Detect programming language from file extension."""
    _, ext = os.path.splitext(filepath.lower())
    lang_map = {
        ".java": "java",
        ".py": "python",
        ".c": "c", ".h": "c",
        ".cpp": "cpp", ".cxx": "cpp", ".cc": "cpp", ".hpp": "cpp", ".hxx": "cpp",
        ".cs": "csharp",
        ".js": "javascript", ".jsx": "javascript",
        ".ts": "typescript", ".tsx": "typescript",
        ".go": "go",
        ".rb": "ruby",
        ".swift": "swift",
        ".kt": "kotlin", ".kts": "kotlin",
        ".rs": "rust",
        ".lua": "lua",
        ".php": "php",
        ".scala": "scala",
        ".m": "objectivec", ".mm": "objectivec",
        ".pl": "perl", ".pm": "perl",
        ".gd": "gdscript",
    }
    return lang_map.get(ext, "unknown")

