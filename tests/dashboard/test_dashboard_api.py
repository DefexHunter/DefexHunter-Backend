import pytest


@pytest.mark.asyncio
async def test_dashboard_projects_requires_authentication(client):
    response = await client.get("/api/v1/dashboard/projects")

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_dashboard_projects_returns_empty_list_for_new_user(client, auth_headers):
    response = await client.get("/api/v1/dashboard/projects", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["projects"] == []
    assert body["generated_at"]
