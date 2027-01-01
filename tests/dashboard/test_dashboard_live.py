import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import pytest_asyncio

PATH = "/api/v1/dashboard/ws"


class LiveClient:
    """Drives the app's WebSocket in the test's own event loop."""

    def __init__(self):
        self.to_app = asyncio.Queue()
        self.from_app = asyncio.Queue()

    async def send(self, message):
        await self.to_app.put({"type": "websocket.receive", "text": json.dumps(message)})

    async def next(self):
        event = await asyncio.wait_for(self.from_app.get(), 5)
        if event["type"] == "websocket.close":
            return event["code"]
        return json.loads(event["text"])

    async def expect_silence(self):
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(self.from_app.get(), 0.5)


@asynccontextmanager
async def connect(app, token=None, project_id=None):
    live = LiveClient()
    scope = {
        "type": "websocket",
        "path": PATH,
        "raw_path": PATH.encode(),
        "root_path": "",
        "scheme": "ws",
        "query_string": b"",
        "headers": [],
        "subprotocols": [],
        "client": ("test", 1),
        "server": ("test", 80),
    }
    await live.to_app.put({"type": "websocket.connect"})
    task = asyncio.create_task(app(scope, live.to_app.get, live.from_app.put))
    assert (await live.from_app.get())["type"] == "websocket.accept"
    if token:
        message = {"type": "auth", "token": token}
        if project_id:
            message["project_id"] = str(project_id)
        await live.send(message)
    try:
        yield live
    finally:
        await live.to_app.put({"type": "websocket.disconnect", "code": 1000})
        await asyncio.wait_for(task, 5)


def token_for(user):
    from app.core.security import create_access_token

    return create_access_token(subject=str(user.id), role=user.role.value)


@pytest_asyncio.fixture
async def project(session_factory, seeded_user):
    return await make_project(session_factory, seeded_user)


async def make_project(session_factory, user, name="demo"):
    from app.modules.projects.models import Project

    async with session_factory() as session:
        row = Project(
            name=name,
            repo_full_name=f"alice/{name}",
            branch="main",
            last_commit_sha="a" * 40,
            user_id=user.id,
        )
        session.add(row)
        await session.commit()
        return row


async def start_scan(session_factory, project):
    from app.modules.scans import repository

    async with session_factory() as session:
        return await repository.create_scan(
            session,
            source=project.repo_full_name,
            source_type="github",
            language="python",
            enable_llm=False,
            commit_sha=project.last_commit_sha,
            project_id=project.id,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "message",
    [
        {"type": "auth", "token": "invalid"},
        {"type": "auth"},
        {"token": "x"},
        {"type": "auth", "token": "x", "project_id": "not-a-uuid"},
        ["auth"],
    ],
)
async def test_live_dashboard_rejects_bad_auth(app_context, message):
    async with connect(app_context["app"]) as live:
        await live.send(message)
        assert await live.next() == 4401


@pytest.mark.asyncio
async def test_live_dashboard_pushes_scan_progress(app_context, session_factory, seeded_user, project):
    from app.modules.scans import repository

    async with connect(app_context["app"], token_for(seeded_user)) as live:
        snapshot = await live.next()
        assert snapshot["type"] == "snapshot"
        assert [p["project"]["id"] for p in snapshot["projects"]] == [str(project.id)]

        scan = await start_scan(session_factory, project)
        update = await live.next()
        assert update["type"] == "project_updated"
        assert update["project"]["workflow"]["steps"]["sca"]["status"] == "queued"

        async with session_factory() as session:
            await repository.update_scan_status(session, scan.id, status="analyzing")
        update = await live.next()
        assert update["project"]["workflow"]["steps"]["sca"]["status"] == "running"

        async with session_factory() as session:
            await repository.update_scan_failed(session, scan.id, error_message="boom")
        update = await live.next()
        assert update["project"]["workflow"]["steps"]["sca"]["error_message"] == "boom"


@pytest.mark.asyncio
async def test_live_dashboard_reports_deleted_project(
    app_context, client, auth_headers, seeded_user, project
):
    async with connect(app_context["app"], token_for(seeded_user)) as live:
        await live.next()
        response = await client.delete(f"/api/v1/projects/{project.id}", headers=auth_headers)
        assert response.status_code == 204
        assert await live.next() == {"type": "project_deleted", "project_id": str(project.id)}


@pytest.mark.asyncio
async def test_live_dashboard_hides_other_users_projects(app_context, session_factory, project):
    from app.core.security import hash_password
    from app.modules.auth.models import User, UserRole

    async with session_factory() as session:
        other = User(username="bob", password_hash=hash_password("StrongPass1!"), role=UserRole.USER)
        session.add(other)
        await session.commit()

    async with connect(app_context["app"], token_for(other)) as live:
        assert (await live.next())["projects"] == []
        await start_scan(session_factory, project)
        await live.expect_silence()


@pytest.mark.asyncio
async def test_live_dashboard_closes_when_token_expires(app_context, seeded_user):
    from app.core.config import settings

    token = jwt.encode(
        {
            "sub": str(seeded_user.id),
            "type": "access",
            "exp": datetime.now(timezone.utc) + timedelta(seconds=2),
        },
        settings.SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )
    async with connect(app_context["app"], token) as live:
        assert (await live.next())["type"] == "snapshot"
        assert await live.next() == 4401


@pytest.mark.asyncio
async def test_project_changed_ignores_unknown_project(app_context, seeded_user):
    from app.modules.projects.events import project_changed

    async with connect(app_context["app"], token_for(seeded_user)) as live:
        await live.next()
        await project_changed(uuid.uuid4())
        await live.expect_silence()


@pytest.mark.asyncio
async def test_live_stream_can_follow_one_project(app_context, session_factory, seeded_user, project):
    other = await make_project(session_factory, seeded_user, name="other")
    async with connect(app_context["app"], token_for(seeded_user), project.id) as live:
        snapshot = await live.next()
        assert [p["project"]["id"] for p in snapshot["projects"]] == [str(project.id)]
        await start_scan(session_factory, other)
        await live.expect_silence()
        await start_scan(session_factory, project)
        assert (await live.next())["project"]["project"]["id"] == str(project.id)


@pytest.mark.asyncio
async def test_metrics_progress_is_live_and_moves_the_overall_bar(app_context, seeded_user, project):
    from app.modules.projects.progress import track_step

    async with connect(app_context["app"], token_for(seeded_user)) as live:
        before = (await live.next())["projects"][0]["workflow"]
        assert before["progress_percent"] == 20

        async with track_step(project.id, "metrics", project.last_commit_sha) as progress:
            started = (await live.next())["project"]["workflow"]["steps"]["metrics"]
            assert (started["status"], started["progress_percent"]) == ("running", 0)

            await asyncio.to_thread(progress.update, 30, 60)
            workflow = (await live.next())["project"]["workflow"]
            assert workflow["steps"]["metrics"]["progress_percent"] == 50
            assert workflow["steps"]["metrics"]["label"] == "Extracting metrics (30/60 files)"
            assert workflow["progress_percent"] == 30

            progress.update(60, 60)
            workflow = (await live.next())["project"]["workflow"]
            assert workflow["steps"]["metrics"]["progress_percent"] == 99

        assert (await live.next())["project"]["workflow"]["steps"]["metrics"]["status"] != "running"


@pytest.mark.asyncio
async def test_failed_step_is_reported_until_it_runs_again(app_context, seeded_user, project):
    from fastapi import HTTPException

    from app.modules.projects.progress import step_failure, track_step

    sha = project.last_commit_sha
    with pytest.raises(RuntimeError):
        async with track_step(project.id, "ml", sha):
            raise RuntimeError("model exploded")

    async with connect(app_context["app"], token_for(seeded_user)) as live:
        step = (await live.next())["projects"][0]["workflow"]["steps"]["ml"]
        assert (step["status"], step["error_message"]) == ("failed", "An unexpected error occurred.")

    assert step_failure(project.id, "ml", "b" * 40) is None
    with pytest.raises(HTTPException):
        async with track_step(project.id, "ml", sha):
            raise HTTPException(status_code=409, detail="not ready")
    assert step_failure(project.id, "ml", sha) is None


@pytest.mark.asyncio
async def test_scan_is_ready_only_when_completed(app_context, session_factory, seeded_user, project):
    from app.modules.scans import repository

    scan = await start_scan(session_factory, project)
    async with connect(app_context["app"], token_for(seeded_user)) as live:
        await live.next()
        expected = [
            ("risk_ready", {}, "running", 90),
            ("llm_enriching", {"llm_done": 5, "llm_total": 10}, "running", 94),
            ("completed", {}, "ready", 100),
        ]
        for status, metadata, step_status, percent in expected:
            async with session_factory() as session:
                await repository.update_scan_status(
                    session, scan.id, status=status, cache_metadata=metadata
                )
            step = (await live.next())["project"]["workflow"]["steps"]["sca"]
            assert (step["status"], step["progress_percent"]) == (step_status, percent)


@pytest.mark.asyncio
async def test_interrupted_work_is_closed_at_startup(app_context, session_factory, project):
    from app.modules.metrics.models import ExtractionStatus, FileMetrics
    from app.modules.projects.repository import close_interrupted_extractions, get_status_counts
    from app.modules.scans import repository

    statuses = {"analyzing": "failed", "llm_enriching": "completed", "completed": "completed"}
    scans = {}
    for status in statuses:
        scans[status] = (await start_scan(session_factory, project)).id
        async with session_factory() as session:
            await repository.update_scan_status(session, scans[status], status=status)

    async with session_factory() as session:
        session.add(
            FileMetrics(
                project_id=project.id,
                file_path="a.py",
                commit_sha=project.last_commit_sha,
                status=ExtractionStatus.PENDING,
            )
        )
        await session.commit()
        await repository.close_interrupted_scans(session)
        await close_interrupted_extractions(session)

    async with session_factory() as session:
        for status, expected in statuses.items():
            assert (await repository.get_scan(session, scans[status])).status == expected
        assert (await get_status_counts(session, project.id))["FAILED"] == 1


@pytest.mark.asyncio
async def test_llm_progress_counts_every_issue(monkeypatch):
    from app.modules.static_analysis import llm

    async def explain(index, issue, sem):
        return index, {"summary": "s", "classification": "c", "fix": "f"}

    monkeypatch.setattr(llm, "get_ollama_host", lambda: "http://ollama")
    monkeypatch.setattr(llm, "get_ollama_model", lambda host: "model")
    monkeypatch.setattr(llm, "get_ollama_headers", lambda host: {})
    monkeypatch.setattr(llm, "_process_single_issue", explain)
    seen = []
    issues = [{"code": f"line {i}"} for i in range(3)]
    _, status = await llm.enrich_issues_with_llm(issues, True, 2, lambda *args: seen.append(args))
    assert status == "completed"
    assert seen == [(1, 3), (2, 3), (3, 3)]


@pytest.mark.asyncio
async def test_simultaneous_requests_compute_each_step_once(
    session_factory, client, auth_headers, project, jm1_metrics, monkeypatch
):
    from app.modules.metrics.models import ExtractionStatus, FileMetrics
    from app.modules.projects import service

    async with session_factory() as session:
        session.add(
            FileMetrics(
                project_id=project.id,
                file_path="a.py",
                commit_sha=project.last_commit_sha,
                metrics_json=jm1_metrics,
                status=ExtractionStatus.COMPLETED,
            )
        )
        await session.commit()

    runs = []
    for name in ("_predict_and_save", "_assess_and_save_risk"):
        original = getattr(service, name)

        async def counted(*args, original=original, name=name):
            runs.append(name)
            await asyncio.sleep(0.3)
            return await original(*args)

        monkeypatch.setattr(service, name, counted)
    monkeypatch.setattr(
        "app.modules.defect_prediction.predictor._call_ml_service_batch",
        lambda files, model: [
            {"file_path": f["file_path"], "defect_probability": 0.3, "is_defective": False, "source": "test"}
            for f in files
        ],
    )

    for path in ("predict", "risk-assess"):
        url = f"/api/v1/projects/{project.id}/{path}"
        responses = await asyncio.gather(*(client.post(url, headers=auth_headers) for _ in range(3)))
        assert [r.status_code for r in responses] == [200, 200, 200]
        assert responses[0].json() == responses[1].json() == responses[2].json()
    assert runs == ["_predict_and_save", "_assess_and_save_risk"]


@pytest.mark.asyncio
async def test_single_project_stream_stays_alive_while_other_projects_change(
    app_context, session_factory, seeded_user, project, monkeypatch
):
    from app.modules.dashboard import live as live_module
    from app.modules.projects.events import project_changed

    monkeypatch.setattr(live_module, "PING_INTERVAL_SECONDS", 0.5)
    other = await make_project(session_factory, seeded_user, name="other")
    async with connect(app_context["app"], token_for(seeded_user), project.id) as live:
        await live.next()

        async def busy():
            while True:
                await project_changed(other.id)
                await asyncio.sleep(0.1)

        noise = asyncio.create_task(busy())
        try:
            assert await asyncio.wait_for(live.next(), 2) == {"type": "ping"}
        finally:
            noise.cancel()


@pytest.mark.asyncio
async def test_new_scan_clears_an_earlier_risk_failure(app_context, session_factory, seeded_user, project):
    from fastapi import HTTPException

    from app.modules.projects.progress import track_step

    with pytest.raises(HTTPException):
        async with track_step(project.id, "risk", project.last_commit_sha):
            raise HTTPException(status_code=422, detail="inputs are unusable")

    async with connect(app_context["app"], token_for(seeded_user)) as live:
        steps = (await live.next())["projects"][0]["workflow"]["steps"]
        assert steps["risk"]["error_message"] == "inputs are unusable"
        await start_scan(session_factory, project)
        steps = (await live.next())["project"]["workflow"]["steps"]
        assert steps["risk"]["status"] == "not_started"


@pytest.mark.asyncio
@pytest.mark.parametrize("wrapped", [False, True])
async def test_unexpected_errors_are_not_shown_to_the_user(project, wrapped):
    from fastapi import HTTPException

    from app.modules.projects.progress import step_failure, track_step

    text = "https://x:secret@github.com refused"
    error = HTTPException(status_code=500, detail=text) if wrapped else RuntimeError(text)
    with pytest.raises(type(error)):
        async with track_step(project.id, "ml", project.last_commit_sha):
            raise error
    assert "secret" not in step_failure(project.id, "ml", project.last_commit_sha)


@pytest.mark.asyncio
async def test_interrupted_first_extraction_can_be_run_again(
    app_context, session_factory, client, auth_headers, seeded_user, project, monkeypatch
):
    from app.modules.projects import service
    from app.modules.projects.repository import close_interrupted_extractions

    async with session_factory() as session:
        await close_interrupted_extractions(session)
    async with connect(app_context["app"], token_for(seeded_user)) as live:
        step = (await live.next())["projects"][0]["workflow"]["steps"]["metrics"]
        assert step["status"] == "failed"
        assert "interrupted" in step["error_message"]

    started = []

    async def extract(*args):
        started.append(args[0])

    monkeypatch.setattr(service.metrics_service, "run_extraction", extract)
    url = f"/api/v1/projects/{project.id}/metrics/run"
    assert (await client.post(url, headers=auth_headers)).status_code == 202
    assert started == [project.id]


@pytest.mark.asyncio
async def test_metrics_can_only_be_run_again_by_the_owner(client, session_factory, project):
    from app.core.security import hash_password
    from app.modules.auth.models import User, UserRole

    async with session_factory() as session:
        other = User(username="bob", password_hash=hash_password("StrongPass1!"), role=UserRole.USER)
        session.add(other)
        await session.commit()

    url = f"/api/v1/projects/{project.id}/metrics/run"
    headers = {"Authorization": f"Bearer {token_for(other)}"}
    assert (await client.post(url, headers=headers)).status_code == 404
    assert (await client.post(url)).status_code == 401
