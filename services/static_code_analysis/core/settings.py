"""Default settings for the SCA engine."""

SEVERITY_WEIGHT = {"error": 10, "warning": 3, "note": 1} # Not sure yet
CATEGORY_WEIGHT = {"SECURITY": 1.2, "BUG": 1.0, "MAINTAINABILITY": 0.3} # Not sure yet

SKIP_DIRS = [
    "node_modules", "venv", "env", "__pycache__",
    "build", "dist", "target", ".git",
]
