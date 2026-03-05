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
    """Generate a signed state string.

    ``extra`` can carry arbitrary data (e.g. ``"connect"`` to mark the
    connect flow vs the login/signup flow) that is verified on the callback.
    """
    nonce = os.urandom(16).hex()
    timestamp = str(int(time.time()))
    payload = f"{nonce}.{timestamp}.{extra}"
    sig = hmac.new(
        settings.SECRET_KEY.encode(),
        payload.encode(),
        hashlib.sha256,
    ).hexdigest()
    raw = f"{payload}.{sig}"
    return _b64(raw.encode())


def validate_state(state: str, expected_extra: str = "") -> None:
    """Validate a state string received from GitHub callback.

    Raises HTTP 400 if:
    - The state is missing, malformed, or the HMAC signature is wrong.
    - The state has expired (> STATE_TTL_SECONDS old).
    - The ``extra`` field does not match ``expected_extra``.
    """
    if not state:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing OAuth state parameter. Possible CSRF attack.",
        )

    try:
        padding = "=" * (-len(state) % 4)
        raw = base64.urlsafe_b64decode(state + padding).decode()
        parts = raw.split(".")
        # parts: [nonce, timestamp, extra, signature]
        if len(parts) != 4:
            raise ValueError("wrong part count")
        nonce, timestamp, extra, received_sig = parts
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed OAuth state.",
        )

    # Re-compute HMAC
    payload = f"{nonce}.{timestamp}.{extra}"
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

    # Check extra field (distinguishes login vs connect flows)
    if extra != expected_extra:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OAuth state flow mismatch.",
        )

