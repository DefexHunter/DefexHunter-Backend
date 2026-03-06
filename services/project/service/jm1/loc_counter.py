"""
LOC Counter — Pygments-based per-line classification.

Classifies each line of source code as blank, comment-only, code-and-comment,
or executable (code-only). Works at both file-level and function-level by
accepting source code strings with a pre-created lexer.

JM1 metrics produced:
    LOC_BLANK, LOC_COMMENTS, LOC_CODE_AND_COMMENT, LOC_EXECUTABLE, LOC_TOTAL
"""

from dataclasses import dataclass
from typing import Optional

from pygments import lex
from pygments.lexers import get_lexer_by_name, guess_lexer_for_filename, TextLexer
from pygments.token import Token


@dataclass
class LOCMetrics:
    """Line-of-code classification results."""
    loc_blank: int = 0
    loc_comments: int = 0
    loc_code_and_comment: int = 0
    loc_executable: int = 0
    loc_total: int = 0

    def to_dict(self) -> dict:
        return {
            "LOC_BLANK": self.loc_blank,
            "LOC_COMMENTS": self.loc_comments,
            "LOC_CODE_AND_COMMENT": self.loc_code_and_comment,
            "LOC_EXECUTABLE": self.loc_executable,
            "LOC_TOTAL": self.loc_total,
        }


def get_lexer(filepath: str, source: str = ""):
    """Get the appropriate Pygments lexer for a file."""
    try:
        return guess_lexer_for_filename(filepath, source)
    except Exception:
        try:
            # Fallback: try by extension
            ext = filepath.rsplit(".", 1)[-1] if "." in filepath else ""
            ext_map = {
                "java": "java", "py": "python", "c": "c", "h": "c",
                "cpp": "cpp", "cxx": "cpp", "cc": "cpp", "hpp": "cpp",
                "cs": "csharp", "js": "javascript", "ts": "typescript",
                "go": "go", "rb": "ruby", "swift": "swift",
                "kt": "kotlin", "rs": "rust", "lua": "lua",
                "php": "php", "scala": "scala",
            }
            lang = ext_map.get(ext.lower(), "text")
            return get_lexer_by_name(lang)
        except Exception:
            return TextLexer()


def classify_lines(source: str, lexer=None, filepath: str = "") -> LOCMetrics:
    """
    Classify each line of source code into LOC categories.

    Each line is classified as exactly one of:
        - blank: empty or whitespace-only
        - comment-only: contains only comment tokens (and whitespace)
        - code-and-comment: contains both code and comment tokens
        - executable: contains code but no comments

    Args:
        source: The source code string to classify.
        lexer: Optional pre-created Pygments lexer. If None, guessed from filepath.
        filepath: Used to guess lexer if not provided.

    Returns:
        LOCMetrics with counts for each category.
    """
    if not source or not source.strip():
        return LOCMetrics(loc_total=source.count("\n") + (1 if source and not source.endswith("\n") else 0))

    if lexer is None:
        lexer = get_lexer(filepath, source)

    # Tokenize and track which token types appear on each line
    lines = source.splitlines()
    num_lines = len(lines)

    if num_lines == 0:
        return LOCMetrics()

    # For each line, track: has_code, has_comment, is_blank
    line_has_code = [False] * num_lines
    line_has_comment = [False] * num_lines

    current_line = 0
    for token_type, token_value in lex(source, lexer):
        # Process each token, handling multi-line tokens
        token_lines = token_value.split("\n")

        for i, part in enumerate(token_lines):
            if current_line >= num_lines:
                break

            stripped = part.strip()
            if stripped:  # Non-empty part on this line
                if _is_comment_token(token_type):
                    line_has_comment[current_line] = True
                elif not _is_whitespace_token(token_type):
                    line_has_code[current_line] = True

            # Move to next line after each \n (except the last part)
            if i < len(token_lines) - 1:
                current_line += 1

    # Classify each line
    metrics = LOCMetrics(loc_total=num_lines)
    for i in range(num_lines):
        line_text = lines[i].strip() if i < len(lines) else ""

        if not line_text:
            metrics.loc_blank += 1
        elif line_has_code[i] and line_has_comment[i]:
            metrics.loc_code_and_comment += 1
        elif line_has_comment[i] and not line_has_code[i]:
            metrics.loc_comments += 1
        elif line_has_code[i]:
            metrics.loc_executable += 1
        else:
            # Line has content but no recognized code or comment tokens
            # Treat as executable (e.g., preprocessor directives, annotations)
            metrics.loc_executable += 1

    return metrics


def _is_comment_token(token_type) -> bool:
    """Check if a Pygments token type is a comment."""
    return token_type in Token.Comment or (
        hasattr(token_type, "parent") and _token_is_subtype(token_type, Token.Comment)
    )


def _is_whitespace_token(token_type) -> bool:
    """Check if a token is whitespace/newline."""
    return (token_type in Token.Text or
            token_type is Token.Text.Whitespace or
            token_type is Token.Whitespace)


def _token_is_subtype(token_type, parent_type) -> bool:
    """Check if token_type is a subtype of parent_type."""
    try:
        return token_type is parent_type or str(token_type).startswith(str(parent_type))
    except Exception:
        return False

