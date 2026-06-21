import uuid
from pathlib import Path
from types import SimpleNamespace

import app.db.metadata  # noqa: F401
from app.modules.metrics.extractor import _build_rows
from app.modules.metrics.models import ExtractionStatus


def test_build_rows_converts_absolute_paths_to_relative_paths():
    # Arrange
    project_id = uuid.uuid4()
    clone_dir = Path("/tmp/repo")
    result = SimpleNamespace(function_metrics=[{"name": "main"}])
    file_metrics_dict = {
        "file": {
            "file_path": "/tmp/repo/app/main.py",
            "LOC_TOTAL": 25,
        }
    }
    results_by_path = {"/tmp/repo/app/main.py": result}

    # Act
    rows = _build_rows(
        project_id=project_id,
        commit_sha="abc123",
        file_metrics_dict=file_metrics_dict,
        results_by_path=results_by_path,
        clone_dir=clone_dir,
    )

    # Assert
    assert len(rows) == 1
    assert rows[0].project_id == project_id
    assert rows[0].file_path == "app/main.py"
    assert rows[0].commit_sha == "abc123"
    assert rows[0].metrics_json == {"LOC_TOTAL": 25}
    assert rows[0].function_metrics == [{"name": "main"}]
    assert rows[0].status == ExtractionStatus.COMPLETED


def test_build_rows_uses_empty_function_metrics_when_no_analyzer_result_exists():
    # Arrange
    project_id = uuid.uuid4()
    clone_dir = Path("/tmp/repo")
    file_metrics_dict = {
        "file": {
            "file_path": "/tmp/repo/app/main.py",
            "LOC_TOTAL": 25,
        }
    }

    # Act
    rows = _build_rows(
        project_id=project_id,
        commit_sha="abc123",
        file_metrics_dict=file_metrics_dict,
        results_by_path={},
        clone_dir=clone_dir,
    )

    # Assert
    assert rows[0].function_metrics == []


def test_build_rows_creates_one_row_per_metrics_entry():
    # Arrange
    project_id = uuid.uuid4()
    clone_dir = Path("/tmp/repo")
    file_metrics_dict = {
        "a": {"file_path": "/tmp/repo/a.py", "LOC_TOTAL": 1},
        "b": {"file_path": "/tmp/repo/b.py", "LOC_TOTAL": 2},
    }

    # Act
    rows = _build_rows(
        project_id=project_id,
        commit_sha="abc123",
        file_metrics_dict=file_metrics_dict,
        results_by_path={},
        clone_dir=clone_dir,
    )

    # Assert
    assert [row.file_path for row in rows] == ["a.py", "b.py"]
    assert [row.metrics_json for row in rows] == [{"LOC_TOTAL": 1}, {"LOC_TOTAL": 2}]


def test_build_rows_skips_entries_without_file_path():
    # Arrange
    project_id = uuid.uuid4()
    clone_dir = Path("/tmp/repo")
    file_metrics_dict = {"bad": {"LOC_TOTAL": 25}}

    # Act
    rows = _build_rows(
        project_id=project_id,
        commit_sha="abc123",
        file_metrics_dict=file_metrics_dict,
        results_by_path={},
        clone_dir=clone_dir,
    )

    # Assert
    assert rows == []


def test_build_rows_skips_entries_with_empty_file_path():
    # Arrange
    project_id = uuid.uuid4()
    clone_dir = Path("/tmp/repo")
    file_metrics_dict = {"bad": {"file_path": "", "LOC_TOTAL": 25}}

    # Act
    rows = _build_rows(
        project_id=project_id,
        commit_sha="abc123",
        file_metrics_dict=file_metrics_dict,
        results_by_path={},
        clone_dir=clone_dir,
    )

    # Assert
    assert rows == []


def test_build_rows_falls_back_to_basename_for_paths_outside_clone_dir():
    # Arrange
    project_id = uuid.uuid4()
    clone_dir = Path("/tmp/repo")
    file_metrics_dict = {"file": {"file_path": "/other/place/main.py", "LOC_TOTAL": 25}}

    # Act
    rows = _build_rows(
        project_id=project_id,
        commit_sha="abc123",
        file_metrics_dict=file_metrics_dict,
        results_by_path={},
        clone_dir=clone_dir,
    )

    # Assert
    assert rows[0].file_path == "main.py"
