"""
Halstead Calculator — Pygments-based operator/operand counting + Halstead formulas.

Tokenizes source code with Pygments and classifies tokens as operators or operands,
then computes all Halstead metrics using standard formulas.

JM1 metrics produced:
    HALSTEAD_CONTENT (I), HALSTEAD_DIFFICULTY (D), HALSTEAD_EFFORT (E),
    HALSTEAD_ERROR_EST (B), HALSTEAD_LENGTH (N), HALSTEAD_LEVEL (L),
    HALSTEAD_PROG_TIME (T), HALSTEAD_VOLUME (V),
    NUM_OPERANDS (N2), NUM_OPERATORS (N1),
    NUM_UNIQUE_OPERANDS (n2), NUM_UNIQUE_OPERATORS (n1)

Supports both file-level and function-level computation by accepting source strings.
Token classification can be cached per file and sliced by line range for function-level
extraction without re-tokenizing.
"""

import math
from dataclasses import dataclass
from typing import List, Optional

from pygments import lex
from pygments.token import Token


@dataclass
class HalsteadMetrics:
    """All Halstead metrics + raw operator/operand counts."""
    # Raw counts
    num_unique_operators: int = 0   # n1
    num_unique_operands: int = 0    # n2
    num_operators: int = 0          # N1
    num_operands: int = 0           # N2

    # Derived metrics
    halstead_length: int = 0        # N = N1 + N2
    halstead_vocabulary: int = 0    # n = n1 + n2
    halstead_volume: float = 0.0    # V = N * log2(n)
    halstead_difficulty: float = 0.0  # D = (n1/2) * (N2/n2)
    halstead_effort: float = 0.0    # E = D * V
    halstead_level: float = 0.0     # L = 1/D
    halstead_content: float = 0.0   # I = L * V  (intelligent content)
    halstead_prog_time: float = 0.0  # T = E / 18
    halstead_error_est: float = 0.0  # B = V / 3000

    def to_dict(self) -> dict:
        return {
            "NUM_UNIQUE_OPERATORS": self.num_unique_operators,
            "NUM_UNIQUE_OPERANDS": self.num_unique_operands,
            "NUM_OPERATORS": self.num_operators,
            "NUM_OPERANDS": self.num_operands,
            "HALSTEAD_LENGTH": self.halstead_length,
            "HALSTEAD_VOLUME": round(self.halstead_volume, 2),
            "HALSTEAD_DIFFICULTY": round(self.halstead_difficulty, 2),
            "HALSTEAD_EFFORT": round(self.halstead_effort, 2),
            "HALSTEAD_LEVEL": round(self.halstead_level, 6),
            "HALSTEAD_CONTENT": round(self.halstead_content, 2),
            "HALSTEAD_PROG_TIME": round(self.halstead_prog_time, 2),
            "HALSTEAD_ERROR_EST": round(self.halstead_error_est, 6),
        }


@dataclass
class TokenInfo:
    """A classified token with its line number."""
    value: str
    is_operator: bool  # True = operator, False = operand
    line: int          # 1-based line number


def tokenize_source(source: str, lexer) -> List[TokenInfo]:
    """
    Tokenize source code and classify each token as operator or operand.

    Classification rules:
        Operators: Token.Operator, Token.Keyword (control flow + type keywords),
                   Token.Punctuation (braces, parens, semicolons, etc.)
        Operands:  Token.Name.*, Token.Literal.*, Token.String.*, Token.Number.*

    Tokens that are comments, whitespace, or newlines are skipped.

    Args:
        source: Source code string.
        lexer: A Pygments lexer instance.

    Returns:
        List of TokenInfo objects with classification and line numbers.
    """
    tokens: List[TokenInfo] = []
    current_line = 1

    for token_type, token_value in lex(source, lexer):
        # Count newlines in this token to track line numbers
        newlines = token_value.count("\n")

        # Skip whitespace, comments, and empty tokens
        stripped = token_value.strip()
        if not stripped:
            current_line += newlines
            continue

        if _is_comment(token_type):
            current_line += newlines
            continue

        # Classify the token
        if _is_operator(token_type):
            # Split multi-character punctuation into individual operators
            # e.g., ">>" stays as one, but we keep the full token value
            tokens.append(TokenInfo(
                value=stripped.lower(),  # Normalize keywords to lowercase
                is_operator=True,
                line=current_line,
            ))
        elif _is_operand(token_type):
            tokens.append(TokenInfo(
                value=stripped,
                is_operator=False,
                line=current_line,
            ))
        # else: skip unclassifiable tokens (e.g., Token.Text with content)

        current_line += newlines

    return tokens


def compute_halstead(source: str, lexer, precomputed_tokens: Optional[List[TokenInfo]] = None) -> HalsteadMetrics:
    """
    Compute all Halstead metrics for a source code string.

    Args:
        source: Source code string.
        lexer: A Pygments lexer instance.
        precomputed_tokens: Optional pre-tokenized list (avoids re-tokenizing).

    Returns:
        HalsteadMetrics with all raw counts and derived values.
    """
    tokens = precomputed_tokens if precomputed_tokens is not None else tokenize_source(source, lexer)
    return _compute_from_tokens(tokens)


def compute_halstead_for_range(all_tokens: List[TokenInfo], start_line: int, end_line: int) -> HalsteadMetrics:
    """
    Compute Halstead metrics for a line range (function-level) using pre-tokenized file data.

    This avoids re-tokenizing the entire file for each function — just slice
    the token list by line range.

    Args:
        all_tokens: Full file token list from tokenize_source().
        start_line: 1-based start line of the function.
        end_line: 1-based end line of the function (inclusive).

    Returns:
        HalsteadMetrics for the function.
    """
    func_tokens = [t for t in all_tokens if start_line <= t.line <= end_line]
    return _compute_from_tokens(func_tokens)


def _compute_from_tokens(tokens: List[TokenInfo]) -> HalsteadMetrics:
    """Compute Halstead metrics from a list of classified tokens."""
    operators = [t.value for t in tokens if t.is_operator]
    operands = [t.value for t in tokens if not t.is_operator]

    n1 = len(set(operators))   # unique operators
    n2 = len(set(operands))    # unique operands
    N1 = len(operators)        # total operators
    N2 = len(operands)         # total operands

    N = N1 + N2                # program length
    n = n1 + n2                # vocabulary size

    # Guard against edge cases
    if n == 0 or N == 0:
        return HalsteadMetrics(
            num_unique_operators=n1,
            num_unique_operands=n2,
            num_operators=N1,
            num_operands=N2,
            halstead_length=N,
            halstead_vocabulary=n,
        )

    V = N * math.log2(n) if n > 1 else 0.0       # Volume
    D = (n1 / 2.0) * (N2 / n2) if n2 > 0 else 0.0  # Difficulty
    E = D * V                                       # Effort
    L = 1.0 / D if D > 0 else 0.0                  # Level
    I = L * V                                       # Intelligent content
    T = E / 18.0                                    # Time to program (seconds)
    B = V / 3000.0                                  # Estimated bugs

    return HalsteadMetrics(
        num_unique_operators=n1,
        num_unique_operands=n2,
        num_operators=N1,
        num_operands=N2,
        halstead_length=N,
        halstead_vocabulary=n,
        halstead_volume=V,
        halstead_difficulty=D,
        halstead_effort=E,
        halstead_level=L,
        halstead_content=I,
        halstead_prog_time=T,
        halstead_error_est=B,
    )


def _is_comment(token_type) -> bool:
    """Check if token is a comment."""
    return token_type in Token.Comment


def _is_operator(token_type) -> bool:
    """
    Check if token is an operator.

    Operators include:
        - Token.Operator and subtypes (+, -, *, /, =, ==, etc.)
        - Token.Keyword and subtypes (if, while, for, return, class, etc.)
        - Token.Punctuation ({, }, (, ), ;, ,, etc.)
    """
    return (
        token_type in Token.Operator or
        token_type in Token.Keyword or
        token_type in Token.Punctuation
    )


def _is_operand(token_type) -> bool:
    """
    Check if token is an operand.

    Operands include:
        - Token.Name and subtypes (variables, functions, classes)
        - Token.Literal and subtypes
        - Token.String and subtypes
        - Token.Number and subtypes
    """
    return (
        token_type in Token.Name or
        token_type in Token.Literal or
        token_type in Token.String or
        token_type in Token.Number or
        token_type in Token.Keyword.Constant
    )

