from datetime import datetime, timedelta, timezone
from hashlib import sha256
from typing import Any

import jwt
import bcrypt
from cryptography.fernet import Fernet

from app.core.config import settings

# Re-export so callers can catch a single exception type
JWTError = jwt.PyJWTError

# ---------------------------------------------------------------------------
# Password hashing (bcrypt)
# ---------------------------------------------------------------------------

def hash_password(plain_password: str) -> str:
    return bcrypt.hashpw(plain_password.encode(), bcrypt.gensalt()).decode()


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(plain_password.encode(), hashed_password.encode())


# ---------------------------------------------------------------------------
# JWT helpers
# ---------------------------------------------------------------------------


def create_access_token(subject: str, role: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
    )
    payload: dict[str, Any] = {
        "sub": subject,
        "role": role,
        "exp": expire,
        "type": "access",
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def create_refresh_token(subject: str) -> tuple[str, datetime]:
    """Return (encoded_jwt, expires_at_datetime) so callers can persist the expiry."""
    expires_at = datetime.now(timezone.utc) + timedelta(
        days=settings.REFRESH_TOKEN_EXPIRE_DAYS
    )
    payload: dict[str, Any] = {
        "sub": subject,
        "exp": expires_at,
        "type": "refresh",
    }
    token = jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    return token, expires_at


def decode_token(token: str) -> dict[str, Any]:
    """Decode and validate a JWT. Raises jwt.PyJWTError on failure."""
    return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])


def hash_token(token: str) -> str:
    """Return the SHA-256 hex digest of a token.

    Store this in the DB instead of the raw JWT so a DB leak never exposes
    live tokens.  Always hash before any DB read/write involving a token.
    """
    return sha256(token.encode()).hexdigest()


# ---------------------------------------------------------------------------
# OTP helpers
# ---------------------------------------------------------------------------

import secrets


def generate_otp() -> str:
    """Return a cryptographically random 6-digit OTP string."""
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_otp(otp: str) -> str:
    """SHA-256 hex digest of the OTP — store this, never the raw code."""
    return sha256(otp.encode()).hexdigest()


# ---------------------------------------------------------------------------
# Fernet encryption for GitHub tokens
# ---------------------------------------------------------------------------

# Build the Fernet instance once at module load so we don't pay key-parsing
# cost on every encrypt/decrypt call.  The lambda defers construction until
# the first call so the module can be imported even before settings are loaded
# (e.g. during Alembic env.py startup when FERNET_KEY may be empty).
_fernet_instance: Fernet | None = None


def _fernet() -> Fernet:
    global _fernet_instance
    if _fernet_instance is None:
        if not settings.FERNET_KEY:
            raise RuntimeError("FERNET_KEY or ENCRYPTION_KEY must be set.")
        _fernet_instance = Fernet(settings.FERNET_KEY.encode())
    return _fernet_instance


def encrypt_github_token(plain_token: str) -> str:
    return _fernet().encrypt(plain_token.encode()).decode()


def decrypt_github_token(encrypted_token: str) -> str:
    return _fernet().decrypt(encrypted_token.encode()).decode()

