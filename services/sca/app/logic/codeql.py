"""CodeQL database creation and analysis (parameterized paths)."""

import subprocess
from pathlib import Path

from .languages import LANGUAGE_CONFIG
from .codeql_runtime import build_analyze_command, build_create_command


def run_codeql_analysis(
    language: str,
    workspace: Path,
    db_path: Path,
    sarif_path: Path,
    progress_callback=None,
) -> None:
    """Create a CodeQL database and run security analysis."""
    if language not in LANGUAGE_CONFIG:
        raise ValueError(f"Unsupported language: {language}")

    config = LANGUAGE_CONFIG[language]

    cmd = build_create_command(language, workspace, db_path)

    if progress_callback:
        progress_callback(f"Creating CodeQL database for {config['name']}...")

    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise subprocess.CalledProcessError(
            result.returncode, cmd, result.stdout, result.stderr
        )

    if progress_callback:
        progress_callback("Running security analysis...")

    analyze_cmd = build_analyze_command(language, db_path, sarif_path)

    result = subprocess.run(analyze_cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise subprocess.CalledProcessError(
            result.returncode, analyze_cmd, result.stdout, result.stderr
        )
