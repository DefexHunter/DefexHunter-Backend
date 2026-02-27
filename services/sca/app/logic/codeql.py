"""CodeQL database creation and analysis (parameterized paths)."""

import subprocess
from pathlib import Path

from ..core.config import settings
from .languages import LANGUAGE_CONFIG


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

    cmd = [
        "codeql", "database", "create",
        str(db_path),
        f"--language={config['codeql_lang']}",
        "--source-root", str(workspace),
        "--overwrite",
        f"--threads={settings.CODEQL_THREADS}",
        f"--ram={settings.CODEQL_RAM}",
    ]

    if config.get("buildless", False):
        cmd.append("--build-mode=none")

    if progress_callback:
        progress_callback(f"Creating CodeQL database for {config['name']}...")

    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise subprocess.CalledProcessError(
            result.returncode, cmd, result.stdout, result.stderr
        )

    if progress_callback:
        progress_callback("Running security analysis...")

    analyze_cmd = [
        "codeql", "database", "analyze",
        str(db_path),
        config["queries"],
        "--format=sarifv2.1.0",
        "--output", str(sarif_path),
        f"--threads={settings.CODEQL_THREADS}",
        f"--ram={settings.CODEQL_RAM}",
        "--download",
    ]

    result = subprocess.run(analyze_cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise subprocess.CalledProcessError(
            result.returncode, analyze_cmd, result.stdout, result.stderr
        )
