import base64
import hashlib
import hmac
import time

import pytest
from fastapi import HTTPException


def test_hash_token_returns_sha256_hex_digest():
    from app.core.security import hash_token

    assert hash_token("refresh-token") == hashlib.sha256(b"refresh-token").hexdigest()


def test_access_and_refresh_tokens_decode_with_expected_types():
    from app.core.security import create_access_token, create_refresh_token, decode_token

    access = create_access_token(subject="user-1", role="admin")
    refresh, expires_at = create_refresh_token(subject="user-1")

    access_payload = decode_token(access)
    refresh_payload = decode_token(refresh)

    assert access_payload["sub"] == "user-1"
    assert access_payload["role"] == "admin"
    assert access_payload["type"] == "access"
    assert refresh_payload["sub"] == "user-1"
    assert refresh_payload["type"] == "refresh"
    assert expires_at.tzinfo is not None


def test_github_token_encryption_round_trip(monkeypatch):
    from app.core import security

    monkeypatch.setattr(security, "_fernet_instance", None)

    encrypted = security.encrypt_github_token("gho_secret")

    assert encrypted != "gho_secret"
    assert security.decrypt_github_token(encrypted) == "gho_secret"


def test_oauth_state_round_trip_with_extra():
    from app.core.oauth_state import generate_state, validate_state

    state = generate_state(extra="connect:user-id")

    assert validate_state(state, expected_extra_prefix="connect:") == "connect:user-id"


def test_oauth_state_rejects_flow_mismatch():
    from app.core.oauth_state import generate_state, validate_state

    state = generate_state(extra="connect:user-id")

    with pytest.raises(HTTPException) as exc:
        validate_state(state, expected_extra_prefix="login:")

    assert exc.value.status_code == 400
    assert exc.value.detail == "OAuth state flow mismatch."


def test_oauth_state_rejects_tampered_signature():
    from app.core.oauth_state import generate_state, validate_state

    state = generate_state(extra="connect:user-id")
    tampered = state[:-1] + ("A" if state[-1] != "A" else "B")

    with pytest.raises(HTTPException) as exc:
        validate_state(tampered)

    assert exc.value.status_code == 400


def test_oauth_state_rejects_expired_state():
    from app.core.config import settings
    from app.core.oauth_state import _b64, validate_state

    payload = f"nonce.{int(time.time()) - 601}."
    signature = hmac.new(
        settings.SECRET_KEY.encode(),
        payload.encode(),
        hashlib.sha256,
    ).hexdigest()
    expired_state = _b64(f"{payload}.{signature}".encode())

    with pytest.raises(HTTPException) as exc:
        validate_state(expired_state)

    assert exc.value.detail == "OAuth state has expired. Please restart the login flow."


def test_oauth_state_rejects_malformed_base64_payload():
    from app.core.oauth_state import validate_state

    malformed = base64.urlsafe_b64encode(b"not.enough.parts").rstrip(b"=").decode()

    with pytest.raises(HTTPException) as exc:
        validate_state(malformed)

    assert exc.value.detail == "Malformed OAuth state."
