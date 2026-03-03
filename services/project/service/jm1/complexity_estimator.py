"""
Complexity Estimator — Essential and Design complexity approximation.

Approximates McCabe's essential complexity ev(G) and design complexity iv(G)
using token-level analysis with Pygments. Falls back gracefully when CodeQL
data is unavailable.

Essential Complexity ev(G):
    Measures how much unstructured control flow exists (goto, multiple returns,
    labeled breaks). For purely structured code, ev(G) = 1.
    Formula: ev(G) = 1 + unstructured_flow_points

Design Complexity iv(G):
    Measures the complexity of a module's interaction with other modules.
    Counts decision points (if/while/for/switch) where at least one branch
    contains a function/method call.
    Formula: iv(G) = 1 + call_bearing_decision_count

JM1 metrics produced:
    ESSENTIAL_COMPLEXITY, DESIGN_COMPLEXITY, BRANCH_COUNT
"""

import re
from typing import Optional, Dict

from pygments import lex


# Language-specific patterns for unstructured control flow
_GOTO_KEYWORDS = {"goto"}
_MULTI_RETURN_LANGUAGES = {
    "java", "c", "cpp", "csharp", "javascript", "typescript",
    "go", "rust", "kotlin", "swift", "php", "scala",
}

# Decision keywords and operators per language family
_DECISION_KEYWORDS = {
    "if", "else", "elif", "elsif", "elseif",  # Conditionals
    "while", "for", "do",                     # Loops
    "switch", "case", "default",              # Switches
    "catch",                                  # Exception handling
    "unless",                                 # Ruby/Perl
    "when", "match", "select",                # Modern pattern matching
}

_DECISION_OPERATORS = {"&&", "||", "and", "or", "?"}
_EXIT_KEYWORDS = {"return", "throw"}

# Call patterns — function/method invocations
_CALL_PATTERN = re.compile(
    r'[a-zA-Z_]\w*\s*\('       # function_name(
    r'|[a-zA-Z_]\w*\.\w+\s*\('  # obj.method(
    r'|\bnew\s+\w+'              # new Constructor
)


def estimate_essential_complexity(
    source: str,
    lexer,
    cyclomatic_complexity: int,
    language: str = ""
) -> int:
    """
    Estimate essential complexity ev(G) for a function.

    Essential complexity measures unstructured control flow:
        - goto statements
        - Multiple return/break/continue that disrupt structured flow
        - Labeled breaks (Java)
        - Early returns from nested blocks

    For purely structured code, ev(G) = 1.
    Must satisfy: 1 <= ev(G) <= v(G) (cyclomatic complexity).

    Args:
        source: Function source code.
        lexer: Pygments lexer for tokenization.
        cyclomatic_complexity: The function's cyclomatic complexity v(G).
        language: Language identifier for language-specific rules.

    Returns:
        Estimated essential complexity (integer >= 1).
    """
    if not source.strip():
        return 1

    unstructured_points = 0

    # Tokenize and scan for unstructured flow
    keywords = []
    for token_type, token_value in lex(source, lexer):
        stripped = token_value.strip()
        if not stripped:
            continue

        tstr = str(token_type)

        if tstr.startswith("Token.Keyword"):
            keywords.append(stripped.lower())

    # 1. Count goto statements
    goto_count = sum(1 for kw in keywords if kw in _GOTO_KEYWORDS)
    unstructured_points += goto_count

    # 2. Count multiple return/throw statements (beyond the first)
    exit_count = sum(1 for kw in keywords if kw in _EXIT_KEYWORDS)
    if exit_count > 1:
        unstructured_points += exit_count - 1

    # 3. Count labeled breaks/continues (Java-specific: 'break label;')
    if language.lower() in ("java", "kotlin"):
        # Look for 'break' or 'continue' followed by a label
        labeled_breaks = _count_labeled_breaks(source)
        unstructured_points += labeled_breaks

    # 4. Count throw/raise outside try blocks (simplified)
    throw_count = sum(1 for kw in keywords if kw in ("throw", "raise"))
    try_count = sum(1 for kw in keywords if kw == "try")
    if throw_count > try_count:
        unstructured_points += throw_count - try_count

    # Essential complexity = 1 + unstructured points
    ev = 1 + unstructured_points

    # Clamp: 1 <= ev(G) <= v(G)
    ev = max(1, min(ev, cyclomatic_complexity)) if cyclomatic_complexity > 0 else 1

    return ev


def estimate_design_complexity(
    source: str,
    lexer,
    cyclomatic_complexity: int,
    language: str = ""
) -> int:
    """
    Estimate design complexity iv(G) for a function.

    Design complexity measures module interaction complexity — specifically,
    how many decision points involve calls to other modules/functions.

    A decision point "bears a call" if any branch of that decision contains
    a function or method call.

    Must satisfy: 1 <= iv(G) <= v(G).

    Args:
        source: Function source code.
        lexer: Pygments lexer for tokenization.
        cyclomatic_complexity: The function's cyclomatic complexity v(G).
        language: Language identifier.

    Returns:
        Estimated design complexity (integer >= 1).
    """
    if not source.strip():
        return 1

    lines = source.splitlines()
    num_lines = len(lines)

    # Build a map: which lines have decision keywords, which lines have calls
    decision_lines = set()
    call_lines = set()

    # Token scan for decision keywords
    current_line = 0
    for token_type, token_value in lex(source, lexer):
        newlines = token_value.count("\n")
        stripped = token_value.strip()

        tstr = str(token_type)

        if stripped:
            if tstr.startswith("Token.Keyword"):
                if stripped.lower() in _DECISION_KEYWORDS:
                    decision_lines.add(current_line)
            elif tstr.startswith("Token.Operator"):
                if stripped.lower() in _DECISION_OPERATORS:
                    decision_lines.add(current_line)

        current_line += newlines

    # Regex scan for function calls (more reliable than token-only)
    for i, line in enumerate(lines):
        if _CALL_PATTERN.search(line):
            call_lines.add(i)

    # Count decision points where nearby lines (within a scope window) contain calls
    # Heuristic: a decision on line L "bears a call" if any line in [L, L+scope_window]
    # contains a call. scope_window approximates the block governed by the decision.
    scope_window = _estimate_scope_window(lines)
    call_bearing_decisions = 0

    for d_line in decision_lines:
        # Check if any line in the decision's scope has a call
        for offset in range(scope_window + 1):
            check_line = d_line + offset
            if check_line in call_lines:
                call_bearing_decisions += 1
                break

    iv = 1 + call_bearing_decisions

    # Clamp: 1 <= iv(G) <= v(G)
    iv = max(1, min(iv, cyclomatic_complexity)) if cyclomatic_complexity > 0 else 1

    return iv


def compute_branch_count(cyclomatic_complexity: int) -> int:
    """
    Compute branch count from cyclomatic complexity.

    Standard derivation: BRANCH_COUNT = 2 * (v(G) - 1) for structured code.
    Represents the number of edges in the control flow graph minus the nodes plus 2.

    In JM1 dataset, BRANCH_COUNT counts the total number of branches
    (each decision point contributes 2 branches: true and false).

    Args:
        cyclomatic_complexity: McCabe's cyclomatic complexity v(G).

    Returns:
        Branch count (integer >= 0).
    """
    if cyclomatic_complexity <= 1:
        return 0
    return 2 * (cyclomatic_complexity - 1)


def _count_labeled_breaks(source: str) -> int:
    """Count labeled break/continue statements (Java/Kotlin)."""
    # Pattern: 'break LABEL;' or 'continue LABEL;'
    pattern = re.compile(r'\b(break|continue)\s+[a-zA-Z_]\w*\s*;', re.MULTILINE)
    return len(pattern.findall(source))


def _estimate_scope_window(lines: list) -> int:
    """
    Estimate a reasonable scope window for associating calls with decisions.

    For small functions (< 20 lines), use a window of 5.
    For larger functions, use ~20% of function length, capped at 15.
    """
    n = len(lines)
    if n < 20:
        return min(5, n)
    return min(15, max(5, n // 5))


def merge_codeql_complexity(
    function_metrics: dict,
    codeql_results: Optional[Dict[str, dict]] = None
) -> dict:
    """
    Override estimated complexity with CodeQL-computed values if available.

    Args:
        function_metrics: Dict with estimated ESSENTIAL_COMPLEXITY and DESIGN_COMPLEXITY.
        codeql_results: Optional dict mapping function/class names to CodeQL metrics.

    Returns:
        Updated metrics dict (modified in place and returned).
    """
    if codeql_results is None:
        return function_metrics

    func_name = function_metrics.get("function_name", "")
    file_path = function_metrics.get("file_path", "")

    # Try exact match, then partial match
    cql_key = f"{file_path}:{func_name}"
    cql_data = codeql_results.get(cql_key) or codeql_results.get(func_name)

    if cql_data:
        if "essential_complexity" in cql_data:
            function_metrics["ESSENTIAL_COMPLEXITY"] = cql_data["essential_complexity"]
        if "design_complexity" in cql_data:
            function_metrics["DESIGN_COMPLEXITY"] = cql_data["design_complexity"]

    return function_metrics

