from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
import uuid

import httpx
import pytest
from fastapi import HTTPException


def test_repository_clone_cleans_partial_attempt(monkeypatch, tmp_path):
    from app.modules.repositories import service

    target = tmp_path / "clone"
    calls = 0

    def clone_from(url, path, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            target.mkdir()
            (target / "partial").write_text("partial")
            raise RuntimeError("branch clone failed")
        assert not target.exists()
        return MagicMock()

    monkeypatch.setattr(service.git.Repo, "clone_from", clone_from)
    service._clone_blocking("owner/repo", str(target), None, "main")
    assert calls == 2


def test_github_client_rejects_invalid_json():
    from app.modules.repositories.github_client import _json

    response = MagicMock()
    response.json.side_effect = ValueError("invalid")
    with pytest.raises(HTTPException) as caught:
        _json(response, dict)
    assert caught.value.status_code == 502


@pytest.mark.parametrize(
    ("github_status", "expected_status"),
    [(400, 400), (401, 401), (403, 403), (404, 404), (429, 503), (500, 502)],
)
def test_oauth_github_status_mapping(github_status, expected_status):
    from app.modules.auth.github_service import _raise_github_status

    response = MagicMock(status_code=github_status)
    with pytest.raises(HTTPException) as caught:
        _raise_github_status(response, "GitHub failed.")
    assert caught.value.status_code == expected_status


@pytest.mark.asyncio
async def test_oauth_github_timeout_is_mapped_to_502(monkeypatch):
    from app.modules.auth import github_service

    error = httpx.ConnectError(
        "timeout",
        request=httpx.Request("GET", "https://api.github.com/user"),
    )
    monkeypatch.setattr(
        httpx.AsyncClient,
        "request",
        AsyncMock(side_effect=error),
    )
    with pytest.raises(HTTPException) as caught:
        await github_service._request("GET", "https://api.github.com/user")
    assert caught.value.status_code == 502


def test_fuzzy_engine_does_not_hide_unexpected_failures():
    from app.modules.fuzzy_logic.engine import FuzzyRiskEngine

    engine = object.__new__(FuzzyRiskEngine)
    engine._sim = SimpleNamespace(
        input={},
        compute=lambda: (_ for _ in ()).throw(RuntimeError("bug")),
    )
    with pytest.raises(RuntimeError, match="bug"):
        engine.assess_file(0.1, 0.2, 0.3)


@pytest.mark.asyncio
async def test_all_llm_task_failures_are_marked_failed(monkeypatch):
    from app.modules.static_analysis import llm

    monkeypatch.setattr(llm, "get_ollama_host", lambda: "http://ollama")
    monkeypatch.setattr(llm, "get_ollama_model", lambda host: "model")
    monkeypatch.setattr(llm, "get_ollama_headers", lambda host: {})

    async def fail(*args, **kwargs):
        raise RuntimeError("provider failed")

    monkeypatch.setattr(llm, "_process_single_issue", fail)
    issues, status = await llm.enrich_issues_with_llm(
        [{"code": "x = 1", "category": "quality", "rule_id": "rule"}],
        True,
        1,
    )
    assert status == "failed"
    assert issues[0]["llm_analysis"]["summary"].startswith("[!]")


@pytest.mark.asyncio
async def test_some_llm_task_failures_are_marked_partial(monkeypatch):
    from app.modules.static_analysis import llm

    monkeypatch.setattr(llm, "get_ollama_host", lambda: "http://ollama")
    monkeypatch.setattr(llm, "get_ollama_model", lambda host: "model")
    monkeypatch.setattr(llm, "get_ollama_headers", lambda host: {})

    async def mixed(index, issue, sem):
        if index == 1:
            raise RuntimeError("provider failed")
        return index, {"summary": "ok", "classification": "true", "fix": "fix"}

    monkeypatch.setattr(llm, "_process_single_issue", mixed)
    issues, status = await llm.enrich_issues_with_llm(
        [
            {"code": "x = 1", "category": "quality", "rule_id": "one"},
            {"code": "y = 2", "category": "quality", "rule_id": "two"},
        ],
        True,
        1,
    )
    assert status == "partial"
    assert issues[0]["llm_analysis"]["summary"] == "ok"
    assert issues[1]["llm_analysis"]["summary"].startswith("[!]")


@pytest.mark.asyncio
@pytest.mark.parametrize("all_workers_failed", [False, True])
async def test_metrics_empty_or_all_failed_becomes_terminal_failure(
    monkeypatch, tmp_path, all_workers_failed
):
    from app.modules.metrics import extractor
    from app.modules.metrics.jm1.parallel import FileResult
    from app.modules.metrics.models import ExtractionStatus

    results = []
    if all_workers_failed:
        results = [
            FileResult(
                file_path=str(tmp_path / "broken.py"),
                language="python",
                error="worker_error",
            )
        ]

    @asynccontextmanager
    async def fake_clone(*args, **kwargs):
        yield tmp_path

    class FakeSession:
        def __init__(self):
            self.added = []

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def add(self, row):
            self.added.append(row)

        async def commit(self):
            pass

    session = FakeSession()
    monkeypatch.setattr(extractor, "cloned_repo", fake_clone)
    monkeypatch.setattr(
        extractor,
        "ParallelAnalyzer",
        lambda: SimpleNamespace(analyze=lambda path: results),
    )
    monkeypatch.setattr(extractor, "SessionLocal", lambda: session)
    monkeypatch.setattr(extractor.repository, "delete_by_project", AsyncMock())

    await extractor.run_extraction(
        project_id=uuid.uuid4(),
        repo_full_name="owner/repo",
        branch="main",
        commit_sha="a" * 40,
        github_token_encrypted=None,
    )

    assert len(session.added) == 1
    assert session.added[0].status == ExtractionStatus.FAILED
    assert session.added[0].file_path == "__extraction_error__"


@pytest.mark.asyncio
async def test_scan_failure_persistence_error_is_logged(monkeypatch, caplog):
    from app.modules.scans import pipeline

    monkeypatch.setattr(
        pipeline,
        "_mark_failed",
        AsyncMock(side_effect=RuntimeError("database unavailable")),
    )
    await pipeline._safe_mark_failed(uuid.uuid4(), {"message": "failed"})
    assert "Could not persist failure state" in caplog.text


def test_diagram_scorer_does_not_return_false_zero():
    from app.modules.diagram_analysis.service import DefectScorer

    with pytest.raises(AttributeError):
        DefectScorer().calculate_score([None])


@pytest.mark.asyncio
async def test_diagram_route_rejects_oversized_stream(client):
    response = await client.post(
        "/api/v1/diagram-validation/validate",
        files={"diagram_file": ("diagram.txt", b"x" * 400_001, "text/plain")},
    )
    assert response.status_code == 413


@pytest.mark.asyncio
async def test_report_format_is_rejected_before_project_lookup(client, auth_headers):
    response = await client.get(
        f"/api/v1/reports/projects/{uuid.uuid4()}/combined/export?format=exe",
        headers=auth_headers,
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_project_analysis_does_not_hide_scan_start_failure(monkeypatch):
    from app.modules.projects import service

    monkeypatch.setattr(
        service,
        "get_project",
        AsyncMock(
            return_value=SimpleNamespace(
                repo_full_name="owner/repo",
                branch="main",
                last_commit_sha="a" * 40,
            )
        ),
    )
    monkeypatch.setattr(
        service.scans_service,
        "start_scan",
        AsyncMock(side_effect=HTTPException(status_code=503, detail="unavailable")),
    )
    with pytest.raises(HTTPException) as caught:
        await service.start_project_analysis(
            db=MagicMock(),
            current_user=MagicMock(),
            project_id=uuid.uuid4(),
            github_token=None,
        )
    assert caught.value.status_code == 503


@pytest.mark.asyncio
async def test_report_generator_failure_is_sanitized(
    client, auth_headers, monkeypatch
):
    from app.modules.reports import api

    monkeypatch.setattr(
        api,
        "build_combined_report",
        AsyncMock(return_value=SimpleNamespace(project={"name": "project"})),
    )
    monkeypatch.setattr(
        api,
        "generate_combined_pdf",
        lambda report: (_ for _ in ()).throw(RuntimeError("secret path")),
    )
    response = await client.get(
        f"/api/v1/reports/projects/{uuid.uuid4()}/combined/export?format=pdf",
        headers=auth_headers,
    )
    assert response.status_code == 500
    assert response.json()["detail"] == "Report generation failed."


@pytest.mark.asyncio
async def test_dashboard_isolates_invalid_project_artifacts(
    client, session_factory, seeded_user, auth_headers
):
    from app.modules.projects.models import Project
    from app.modules.scans.models import ScanAnalysis

    async with session_factory() as session:
        project = Project(
            name="Broken Dashboard Data",
            repo_full_name="owner/repo",
            branch="main",
            last_commit_sha="d" * 40,
            user_id=seeded_user.id,
        )
        session.add(project)
        await session.flush()
        session.add(
            ScanAnalysis(
                project_id=project.id,
                source="owner/repo",
                source_type="github",
                commit_sha=project.last_commit_sha,
                status="completed",
                total_issues=1,
                issues=[None],
            )
        )
        await session.commit()
        project_id = project.id

    response = await client.get("/api/v1/dashboard/projects", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["errors"][str(project_id)] == "Project analysis data is invalid."


@pytest.mark.asyncio
async def test_restart_marks_incomplete_jobs_failed(session_factory, seeded_user):
    from app.modules.metrics.models import ExtractionStatus, FileMetrics
    from app.modules.projects import repository as project_repository
    from app.modules.projects.models import Project
    from app.modules.scans import repository as scan_repository
    from app.modules.scans.models import ScanAnalysis

    async with session_factory() as session:
        project = Project(
            name="Interrupted",
            repo_full_name="owner/repo",
            branch="main",
            last_commit_sha="e" * 40,
            user_id=seeded_user.id,
        )
        session.add(project)
        await session.flush()
        metric = FileMetrics(
            project_id=project.id,
            file_path="__placeholder__",
            commit_sha=project.last_commit_sha,
            status=ExtractionStatus.PENDING,
        )
        scan = ScanAnalysis(
            project_id=project.id,
            source="owner/repo",
            source_type="github",
            status="queued",
        )
        session.add_all([metric, scan])
        await session.commit()

        await scan_repository.fail_incomplete_scans(session)
        await project_repository.fail_incomplete_metrics(session)
        await session.refresh(metric)
        await session.refresh(scan)

        assert metric.status == ExtractionStatus.FAILED
        assert scan.status == "failed"


@pytest.mark.asyncio
async def test_automatic_pipeline_failure_is_persisted(session_factory, seeded_user):
    from app.modules.fuzzy_logic import service as fuzzy_service
    from app.modules.projects.models import Project
    from app.modules.projects.service import _persist_pipeline_failure

    async with session_factory() as session:
        project = Project(
            name="Failed Pipeline",
            repo_full_name="owner/repo",
            branch="main",
            last_commit_sha="f" * 40,
            user_id=seeded_user.id,
        )
        session.add(project)
        await session.commit()
        await session.refresh(project)
        project_id = project.id
        commit_sha = project.last_commit_sha

    await _persist_pipeline_failure(project_id, commit_sha, None)

    async with session_factory() as session:
        failure = await fuzzy_service.get_for_project_snapshot(
            session,
            project_id=project_id,
            commit_sha=commit_sha,
            scan_id=None,
        )
        assert failure is not None
        assert failure.result_json["status"] == "failed"
