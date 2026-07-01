import pytest


@pytest.fixture(autouse=True)
def stub_prediction_backend(monkeypatch):
    from app.modules.defect_prediction import service

    monkeypatch.setattr(
        service,
        "predict_files_batch",
        lambda files, model=None: [
            {
                "file_path": item["file_path"],
                "defect_probability": 0.75,
                "is_defective": True,
                "source": "test",
            }
            for item in files
        ],
    )


@pytest.mark.asyncio
async def test_project_predict_reads_real_metrics_and_model(
    client,
    session_factory,
    seeded_user,
    auth_headers,
    jm1_metrics,
):
    from app.modules.metrics.models import ExtractionStatus, FileMetrics
    from app.modules.projects.models import Project

    async with session_factory() as session:
        project = Project(
            name="Test Project",
            repo_full_name="owner/repo",
            branch="main",
            last_commit_sha="a" * 40,
            user_id=seeded_user.id,
        )
        session.add(project)
        await session.flush()
        session.add(
            FileMetrics(
                project_id=project.id,
                file_path="src/main.py",
                commit_sha=project.last_commit_sha,
                metrics_json=jm1_metrics,
                function_metrics=[],
                status=ExtractionStatus.COMPLETED,
            )
        )
        await session.commit()
        project_id = project.id

    response = await client.post(
        f"/api/v1/projects/{project_id}/predict",
        headers=auth_headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["project_id"] == str(project_id)
    assert body["total_files"] == 1
    assert len(body["predictions"]) == 1


@pytest.mark.asyncio
async def test_project_predict_returns_404_when_metrics_are_missing(
    client,
    session_factory,
    seeded_user,
    auth_headers,
):
    from app.modules.projects.models import Project

    async with session_factory() as session:
        project = Project(
            name="Empty Project",
            repo_full_name="owner/repo",
            branch="main",
            last_commit_sha="b" * 40,
            user_id=seeded_user.id,
        )
        session.add(project)
        await session.commit()
        await session.refresh(project)
        project_id = project.id

    response = await client.post(
        f"/api/v1/projects/{project_id}/predict",
        headers=auth_headers,
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_project_risk_assess_runs_in_process_prediction_and_fl(
    client,
    session_factory,
    seeded_user,
    auth_headers,
    jm1_metrics,
):
    from app.modules.metrics.models import ExtractionStatus, FileMetrics
    from app.modules.projects.models import Project

    async with session_factory() as session:
        project = Project(
            name="Risk Project",
            repo_full_name="owner/repo",
            branch="main",
            last_commit_sha="c" * 40,
            user_id=seeded_user.id,
        )
        session.add(project)
        await session.flush()
        session.add_all(
            [
                FileMetrics(
                    project_id=project.id,
                    file_path="src/a.py",
                    commit_sha=project.last_commit_sha,
                    metrics_json=jm1_metrics,
                    function_metrics=[],
                    status=ExtractionStatus.COMPLETED,
                ),
                FileMetrics(
                    project_id=project.id,
                    file_path="src/b.py",
                    commit_sha=project.last_commit_sha,
                    metrics_json={**jm1_metrics, "LOC_TOTAL": 55},
                    function_metrics=[],
                    status=ExtractionStatus.COMPLETED,
                ),
            ]
        )
        await session.commit()
        project_id = project.id

    response = await client.post(
        f"/api/v1/projects/{project_id}/risk-assess",
        headers=auth_headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["project_id"] == str(project_id)
    assert len(body["file_results"]) == 2
    assert body["project_summary"]["total_files"] == 2
