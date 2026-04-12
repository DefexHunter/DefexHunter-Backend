"""OAuth state parameter — generation and validation.

The state is a short-lived, HMAC-signed token that ties the GitHub
authorization redirect to the browser that started it.  This prevents
CSRF attacks and OAuth login-CSRF / account-fixation attacks.

Format (before base64url-encoding):
    <random_nonce>.<hmac_sha256_hex>

The HMAC is computed over the nonce using SECRET_KEY as the key.
Expiry is enforced by embedding a timestamp inside the nonce.
"""

import base64
import hashlib
import hmac
import os
import time

from fastapi import HTTPException, status

from app.core.config import settings

# State tokens are valid for 10 minutes (600 seconds)
STATE_TTL_SECONDS = 600


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def generate_state(extra: str = "") -> str:

    nonce = os.urandom(16).hex()
    timestamp = str(int(time.time()))
    # base64-encode extra so any dots inside it (e.g. JWT) don't break the split
    extra_b64 = _b64(extra.encode()) if extra else ""
    payload = f"{nonce}.{timestamp}.{extra_b64}"
    sig = hmac.new(
        settings.SECRET_KEY.encode(),
        payload.encode(),
        hashlib.sha256,
    ).hexdigest()
    raw = f"{payload}.{sig}"
    return _b64(raw.encode())


def validate_state(state: str, expected_extra_prefix: str = "") -> str:
    if not state:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing OAuth state parameter. Possible CSRF attack.",
        )

    try:
        padding = "=" * (-len(state) % 4)
        raw = base64.urlsafe_b64decode(state + padding).decode()
        parts = raw.split(".")
        # parts: [nonce, timestamp, extra_b64, signature]
        if len(parts) != 4:
            raise ValueError("wrong part count")
        nonce, timestamp, extra_b64, received_sig = parts
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed OAuth state.",
        )

    # Re-compute HMAC over the original payload (with encoded extra)
    payload = f"{nonce}.{timestamp}.{extra_b64}"
    expected_sig = hmac.new(
        settings.SECRET_KEY.encode(),
        payload.encode(),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(expected_sig, received_sig):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid OAuth state signature. Possible CSRF attack.",
        )

    # Check TTL
    try:
        issued_at = int(timestamp)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed OAuth state timestamp.",
        )

    if int(time.time()) - issued_at > STATE_TTL_SECONDS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OAuth state has expired. Please restart the login flow.",
        )

    try:
        extra_padding = "=" * (-len(extra_b64) % 4)
        extra = base64.urlsafe_b64decode(extra_b64 + extra_padding).decode()
    except Exception:
        extra = ""

    # Check extra field prefix (distinguishes login vs connect flows)
    if not extra.startswith(expected_extra_prefix):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OAuth state flow mismatch.",
        )

    return extra

