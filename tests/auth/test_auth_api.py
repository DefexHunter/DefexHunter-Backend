import uuid
from urllib.parse import parse_qs, urlparse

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


@pytest.mark.asyncio
async def test_github_connect_does_not_accept_token_in_query(client):
    from app.core.config import settings

    settings.GITHUB_REDIRECT_URI = "http://localhost:8000/api/v1/auth/github/callback"

    signup_response = await client.post(
        "/api/v1/auth/signup",
        json={"username": "githubconnectuser", "password": "StrongPass1!"},
    )
    access_token = signup_response.json()["access_token"]

    query_response = await client.get(
        f"/api/v1/auth/github/connect?access_token={access_token}",
    )
    assert query_response.status_code == 404

    authorize_response = await client.post(
        "/api/v1/auth/github/connect/authorize",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert authorize_response.status_code == 200
    authorization_url = authorize_response.json()["authorization_url"]
    parsed_url = urlparse(authorization_url)
    params = parse_qs(parsed_url.query)
    assert f"{parsed_url.scheme}://{parsed_url.netloc}{parsed_url.path}" == (
        "https://github.com/login/oauth/authorize"
    )
    assert "access_token=" not in authorization_url
    assert params["redirect_uri"] == ["http://localhost:8000/api/v1/auth/github/callback"]


@pytest.mark.asyncio
async def test_github_callback_handles_connect_state(client, monkeypatch):
    from app.core.oauth_state import generate_state
    from app.modules.auth import api

    user_id = uuid.uuid4()
    state = generate_state(extra=f"connect:{user_id}")
    calls = {}

    async def fake_connect_github_by_user_id(db, connected_user_id, code):
        calls["user_id"] = connected_user_id
        calls["code"] = code

    monkeypatch.setattr(
        api.auth_service,
        "connect_github_by_user_id",
        fake_connect_github_by_user_id,
    )

    client.cookies.set("oauth_state", state)
    response = await client.get(
        f"/api/v1/auth/github/callback?code=test-code&state={state}",
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert response.headers["location"] == "http://localhost:5173/auth/callback?connected=true"
    assert calls == {"user_id": user_id, "code": "test-code"}


@pytest.mark.asyncio
async def test_github_callback_redirects_with_temporary_code(client, monkeypatch):
    from datetime import datetime, timezone
    from app.core.oauth_state import generate_state
    from app.modules.auth import api
    from app.modules.auth.schemas import TokenResponse, UserRead
    from app.modules.auth.models import UserRole

    state = generate_state()
    calls = {}

    async def fake_signup_or_login_github(db, code):
        calls["code"] = code
        user = UserRead(
            id=uuid.uuid4(),
            username="githubuser",
            role=UserRole.USER,
            created_at=datetime.now(timezone.utc)
        )
        tokens = TokenResponse(access_token="fake-access", refresh_token="fake-refresh")
        return tokens, user

    monkeypatch.setattr(
        api.auth_service,
        "signup_or_login_github",
        fake_signup_or_login_github,
    )

    client.cookies.set("oauth_state", state)
    response = await client.get(
        f"/api/v1/auth/github/callback?code=github-code&state={state}",
        follow_redirects=False,
    )

    assert response.status_code == 302
    location = response.headers["location"]
    assert location.startswith("http://localhost:5173/auth/callback?code=")
    
    parsed = urlparse(location)
    code_in_query = parse_qs(parsed.query)["code"][0]
    assert code_in_query is not None


@pytest.mark.asyncio
async def test_exchange_code_success_and_expiry(client, session_factory):
    from app.modules.auth.models import OAuthExchangeCode
    from datetime import datetime, timedelta, timezone
    
    code = uuid.uuid4()
    async with session_factory() as session:
        exchange = OAuthExchangeCode(
            code=code,
            access_token="test-access",
            refresh_token="test-refresh",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=1),
        )
        session.add(exchange)
        await session.commit()

    response = await client.post(
        "/api/v1/auth/github/exchange-code",
        json={"code": str(code)},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["access_token"] == "test-access"
    assert body["refresh_token"] == "test-refresh"

    response2 = await client.post(
        "/api/v1/auth/github/exchange-code",
        json={"code": str(code)},
    )
    assert response2.status_code == 400


@pytest.mark.asyncio
async def test_exchange_code_expired(client, session_factory):
    from app.modules.auth.models import OAuthExchangeCode
    from datetime import datetime, timedelta, timezone
    
    code = uuid.uuid4()
    async with session_factory() as session:
        exchange = OAuthExchangeCode(
            code=code,
            access_token="test-access",
            refresh_token="test-refresh",
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        )
        session.add(exchange)
        await session.commit()

    response = await client.post(
        "/api/v1/auth/github/exchange-code",
        json={"code": str(code)},
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "Exchange code has expired."


@pytest.mark.asyncio
async def test_profile_picture_upload_and_download_flow(client):
    signup_response = await client.post(
        "/api/v1/auth/signup",
        json={"username": "picuser", "password": "StrongPass1!"},
    )
    assert signup_response.status_code == 201
    auth_data = signup_response.json()
    access_token = auth_data["access_token"]

    me_response = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    user_id = me_response.json()["id"]

    png_content = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    files = {"file": ("avatar.png", png_content, "image/png")}
    
    upload_response = await client.post(
        "/api/v1/auth/me/profile-picture",
        headers={"Authorization": f"Bearer {access_token}"},
        files=files,
    )
    assert upload_response.status_code == 200
    upload_data = upload_response.json()
    expected_url = f"/api/v1/auth/users/{user_id}/profile-picture"
    assert upload_data["profile_picture_url"].startswith(expected_url)
    assert "?v=" in upload_data["profile_picture_url"]

    get_me_pic = await client.get(
        "/api/v1/auth/me/profile-picture",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert get_me_pic.status_code == 200
    assert get_me_pic.content == png_content
    assert get_me_pic.headers["content-type"] == "image/png"

    get_user_pic = await client.get(
        f"/api/v1/auth/users/{user_id}/profile-picture",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert get_user_pic.status_code == 200
    assert get_user_pic.content == png_content

    no_auth_me = await client.get("/api/v1/auth/me/profile-picture")
    assert no_auth_me.status_code == 401

    no_auth_user = await client.get(f"/api/v1/auth/users/{user_id}/profile-picture")
    assert no_auth_user.status_code == 401


@pytest.mark.asyncio
async def test_profile_picture_size_limit(client):
    signup_response = await client.post(
        "/api/v1/auth/signup",
        json={"username": "picusersize", "password": "StrongPass1!"},
    )
    access_token = signup_response.json()["access_token"]

    too_large_content = b"\x89PNG\r\n\x1a\n" + b"\x00" * (5 * 1024 * 1024 - 8 + 1)
    files = {"file": ("large.png", too_large_content, "image/png")}

    upload_response = await client.post(
        "/api/v1/auth/me/profile-picture",
        headers={"Authorization": f"Bearer {access_token}"},
        files=files,
    )
    assert upload_response.status_code == 413
    assert "exceeds the maximum limit" in upload_response.json()["detail"]


@pytest.mark.asyncio
async def test_profile_picture_spoofing(client):
    signup_response = await client.post(
        "/api/v1/auth/signup",
        json={"username": "picuserspoof", "password": "StrongPass1!"},
    )
    access_token = signup_response.json()["access_token"]

    spoofed_content = b"Hello, I am actually a text file but pretending to be a PNG."
    files = {"file": ("malicious.png", spoofed_content, "image/png")}

    upload_response = await client.post(
        "/api/v1/auth/me/profile-picture",
        headers={"Authorization": f"Bearer {access_token}"},
        files=files,
    )
    assert upload_response.status_code == 400
    assert "Invalid image format" in upload_response.json()["detail"]


@pytest.mark.asyncio
async def test_profile_picture_idor_patch_prevention(client):
    signup_response = await client.post(
        "/api/v1/auth/signup",
        json={"username": "idoruser", "password": "StrongPass1!"},
    )
    access_token = signup_response.json()["access_token"]

    patch_response = await client.patch(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {access_token}"},
        json={
            "username": "idoruser_updated",
            "profile_picture_url": "/api/v1/auth/users/some-fake-id/profile-picture"
        },
    )
    assert patch_response.status_code == 200
    data = patch_response.json()
    assert data["username"] == "idoruser_updated"
    assert data["profile_picture_url"] is None


@pytest.mark.asyncio
async def test_profile_picture_url_null_if_file_missing(client):
    signup_response = await client.post(
        "/api/v1/auth/signup",
        json={"username": "picuser_missing", "password": "StrongPass1!"},
    )
    access_token = signup_response.json()["access_token"]
    
    me_resp = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    user_id = me_resp.json()["id"]

    # 1. Upload profile picture
    png_content = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    files = {"file": ("avatar.png", png_content, "image/png")}
    upload_response = await client.post(
        "/api/v1/auth/me/profile-picture",
        headers={"Authorization": f"Bearer {access_token}"},
        files=files,
    )
    assert upload_response.status_code == 200
    upload_data = upload_response.json()
    assert upload_data["profile_picture_url"] is not None

    # 2. Delete the physical file from storage
    from app.core.config import settings
    from pathlib import Path
    import os
    
    file_path = Path(settings.PROFILE_PICTURE_DIR) / f"{user_id}.png"
    assert file_path.is_file()
    os.unlink(file_path)
    assert not file_path.is_file()

    # 3. Retrieve profile again and check that profile_picture_url is null
    me_response = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert me_response.status_code == 200
    assert me_response.json()["profile_picture_url"] is None
