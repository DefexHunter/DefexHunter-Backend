import pytest


@pytest.mark.asyncio
async def test_auth_signup_login_refresh_logout_flow(client):
    signup_response = await client.post(
        "/api/v1/auth/signup",
        json={"username": "newuser", "password": "StrongPass1!"},
    )
    assert signup_response.status_code == 201
    signup_body = signup_response.json()
    assert "access_token" in signup_body
    assert "refresh_token" in signup_body

    me_response = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {signup_body['access_token']}"},
    )
    assert me_response.status_code == 200
    assert me_response.json()["username"] == "newuser"

    refresh_response = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": signup_body["refresh_token"]},
    )
    assert refresh_response.status_code == 200
    assert "access_token" in refresh_response.json()

    logout_response = await client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": signup_body["refresh_token"]},
    )
    assert logout_response.status_code == 200

    revoked_refresh_response = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": signup_body["refresh_token"]},
    )
    assert revoked_refresh_response.status_code == 401

    login_response = await client.post(
        "/api/v1/auth/login",
        json={"username": "newuser", "password": "StrongPass1!"},
    )
    assert login_response.status_code == 200
    assert "access_token" in login_response.json()


@pytest.mark.asyncio
async def test_auth_profile_update_round_trip(client):
    signup_response = await client.post(
        "/api/v1/auth/signup",
        json={"username": "profileuser", "password": "StrongPass1!"},
    )
    access_token = signup_response.json()["access_token"]

    update_response = await client.patch(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {access_token}"},
        json={"username": "updateduser"},
    )
    assert update_response.status_code == 200
    assert update_response.json()["username"] == "updateduser"
