import anyio
import base64
import hashlib
import mimetypes
import logging
import re
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException, UploadFile, status
from fastapi.exceptions import RequestValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.oauth_state import generate_state
from app.core.security import (
    JWTError,
    create_access_token,
    create_refresh_token,
    decode_token,
    decrypt_github_token,
    encrypt_github_token,
    hash_password,
    verify_password,
)
from app.modules.auth import github_service, repository
from app.modules.auth.models import OAuthConsumedState, OAuthExchangeCode, User, UserRole
from app.modules.auth.schemas import (
    AuthMessage,
    LoginRequest,
    LogoutRequest,
    PasswordUpdate,
    SignupRequest,
    TokenResponse,
    UserRead,
    UserUpdate,
)

_STRONG_PASSWORD_RE = re.compile(
    r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[!@#$%^&*()_\-+=]).{8,}$"
)
_USERNAME_RE = re.compile(r"^[a-zA-Z0-9_\-]{3,64}$")
OAUTH_RESULT_TTL = timedelta(minutes=1)
OAUTH_STATE_TTL = timedelta(minutes=10)
logger = logging.getLogger(__name__)


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def create_pkce_verifier() -> str:
    return secrets.token_urlsafe(64)


def create_result_nonce() -> str:
    return secrets.token_urlsafe(32)


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def _validate_strong_password(password: str) -> None:
    if not password or not password.strip():
        raise RequestValidationError(errors=[
            {
                "type": "missing",
                "loc": ["body", "password"],
                "msg": "Field required",
                "input": password
            }
        ])
    if not _STRONG_PASSWORD_RE.match(password):
        raise RequestValidationError(errors=[
            {
                "type": "value_error",
                "loc": ["body", "password"],
                "msg": (
                    "Password must be at least 8 characters and include "
                    "uppercase, lowercase, digit, and special character."
                ),
                "input": password
            }
        ])


def _validate_username(username: str) -> None:
    if not username or not username.strip():
        raise RequestValidationError(errors=[
            {
                "type": "missing",
                "loc": ["body", "username"],
                "msg": "Field required",
                "input": username
            }
        ])
    if not _USERNAME_RE.match(username):
        raise RequestValidationError(errors=[
            {
                "type": "value_error",
                "loc": ["body", "username"],
                "msg": (
                    "Username must be 3-64 characters and may only contain "
                    "letters, digits, underscores, and hyphens."
                ),
                "input": username
            }
        ])


def get_github_auth_url_and_state(code_verifier: str) -> tuple[str, str]:
    state = generate_state()
    url = github_service.get_github_auth_url(
        state=state,
        code_challenge=pkce_challenge(code_verifier),
    )
    return url, state



async def _issue_tokens(db: AsyncSession, user: User) -> TokenResponse:
    access = create_access_token(subject=str(user.id), role=user.role.value)
    refresh, expires_at = create_refresh_token(subject=str(user.id))

    await repository.delete_all_for_user(db, user.id)
    await repository.create(db, token=refresh, user_id=user.id, expires_at=expires_at)
    await db.commit()

    return TokenResponse(access_token=access, refresh_token=refresh)


async def signup(db: AsyncSession, data: SignupRequest) -> tuple[TokenResponse, UserRead]:
    errors = []
    if not data.username or not data.username.strip():
        errors.append({
            "type": "missing",
            "loc": ["body", "username"],
            "msg": "Field required",
            "input": data.username
        })
    elif not _USERNAME_RE.match(data.username):
        errors.append({
            "type": "value_error",
            "loc": ["body", "username"],
            "msg": (
                "Username must be 3-64 characters and may only contain "
                "letters, digits, underscores, and hyphens."
            ),
            "input": data.username
        })

    if not data.password or not data.password.strip():
        errors.append({
            "type": "missing",
            "loc": ["body", "password"],
            "msg": "Field required",
            "input": data.password
        })
    elif not _STRONG_PASSWORD_RE.match(data.password):
        errors.append({
            "type": "value_error",
            "loc": ["body", "password"],
            "msg": (
                "Password must be at least 8 characters and include "
                "uppercase, lowercase, digit, and special character."
            ),
            "input": data.password
        })

    if errors:
        raise RequestValidationError(errors=errors)

    existing = await repository.get_by_username(db, data.username)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username already taken.",
        )

    user = User(
        username=data.username,
        password_hash=hash_password(data.password),
        role=UserRole.USER,
    )
    try:
        user = await repository.create_user(db, user)
        tokens = await _issue_tokens(db, user)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username already taken.",
        )

    return tokens, UserRead.model_validate(user)


async def signup_or_login_github(
    db: AsyncSession,
    code: str,
    code_verifier: str,
) -> tuple[TokenResponse, UserRead]:
    github_access_token = await github_service.exchange_code_for_token(
        code,
        code_verifier=code_verifier,
    )
    github_user = await github_service.get_github_user(github_access_token)
    github_id: int = github_user["github_id"]
    github_login: str = github_user["login"]

    user = await repository.get_by_github_id(db, github_id)
    if user:
        user.github_token_encrypted = encrypt_github_token(github_access_token)
        user = await repository.update_user(db, user)
        return await _issue_tokens(db, user), UserRead.model_validate(user)

    username = await _unique_github_username(db, github_login)
    user = User(
        username=username,
        github_id=github_id,
        github_token_encrypted=encrypt_github_token(github_access_token),
        role=UserRole.USER,
    )
    user = await repository.create_user(db, user)
    return await _issue_tokens(db, user), UserRead.model_validate(user)


async def _unique_github_username(db: AsyncSession, base: str) -> str:
    sanitized = re.sub(r"[^a-zA-Z0-9_\-]", "_", base)[:64] or "user"
    if len(sanitized) < 3:
        sanitized = (sanitized + "___")[:3]

    candidate = sanitized
    counter = 2
    while await repository.get_by_username(db, candidate):
        suffix = f"_{counter}"
        max_base_len = 64 - len(suffix)
        candidate = f"{sanitized[:max_base_len]}{suffix}"
        counter += 1
    return candidate


async def connect_github(
    db: AsyncSession,
    current_user: User,
    code: str,
    code_verifier: str,
) -> UserRead:
    if current_user.github_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A GitHub account is already linked to your profile.",
        )

    github_access_token = await github_service.exchange_code_for_token(
        code,
        redirect_uri=settings.GITHUB_REDIRECT_URI,
        code_verifier=code_verifier,
    )
    github_user = await github_service.get_github_user(github_access_token)
    github_id: int = github_user["github_id"]

    existing = await repository.get_by_github_id(db, github_id)
    if existing and existing.id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This GitHub account is already linked to another user.",
        )

    current_user.github_id = github_id
    current_user.github_token_encrypted = encrypt_github_token(github_access_token)
    updated_user = await repository.update_user(db, current_user)
    await db.commit()
    await db.refresh(updated_user)
    return UserRead.model_validate(updated_user)


async def get_github_connect_url_for_user(
    db: AsyncSession,
    user_id: uuid.UUID,
) -> str:
    user = await _get_user_by_id(
        db,
        user_id,
        not_found_status=status.HTTP_401_UNAUTHORIZED,
    )
    if user.github_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A GitHub account is already linked to your profile.",
        )

    state = generate_state(extra=f"connect:{user.id}")
    return github_service.get_github_connect_url(state=state)


async def get_github_connect_url_and_state_for_user(
    db: AsyncSession,
    user_id: uuid.UUID,
    code_verifier: str,
) -> tuple[str, str]:
    user = await _get_user_by_id(
        db,
        user_id,
        not_found_status=status.HTTP_401_UNAUTHORIZED,
    )
    if user.github_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A GitHub account is already linked to your profile.",
        )

    state = generate_state(extra=f"connect:{user.id}")
    url = github_service.get_github_connect_url(
        state=state,
        code_challenge=pkce_challenge(code_verifier),
    )
    return url, state



async def get_github_connect_url_for_access_token(
    db: AsyncSession,
    access_token: str,
) -> str:
    try:
        payload = decode_token(access_token)
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
        )

    if payload.get("type") != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type.",
        )

    user_id_str = payload.get("sub", "")
    if not user_id_str:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload.",
        )

    return await get_github_connect_url_for_user(db, uuid.UUID(user_id_str))


async def connect_github_by_user_id(
    db: AsyncSession,
    user_id: uuid.UUID,
    code: str,
    code_verifier: str,
) -> UserRead:
    user = await _get_user_by_id(db, user_id)
    return await connect_github(db, user, code, code_verifier)


def get_optional_github_token(user: User) -> str | None:
    if not user.github_token_encrypted:
        return None
    return decrypt_github_token(user.github_token_encrypted)


async def create_exchange_code(
    db: AsyncSession,
    access_token: str,
    refresh_token: str,
    result_nonce: str,
) -> str:
    code = uuid.uuid4()
    expires_at = datetime.now(timezone.utc) + OAUTH_RESULT_TTL

    exchange_code_obj = OAuthExchangeCode(
        code=code,
        access_token=access_token,
        refresh_token=refresh_token,
        result_nonce_hash=_sha256(result_nonce),
        expires_at=expires_at,
    )
    db.add(exchange_code_obj)
    await db.commit()
    return str(code)


async def exchange_temp_code(
    db: AsyncSession,
    code_str: str,
    result_nonce: str | None,
) -> TokenResponse:
    if not result_nonce:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing OAuth result binding cookie.",
        )

    try:
        code_uuid = uuid.UUID(code_str)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid exchange code format.",
        )

    result = await db.execute(
        select(OAuthExchangeCode).where(OAuthExchangeCode.code == code_uuid)
    )
    exchange_code_obj = result.scalar_one_or_none()

    if not exchange_code_obj:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Exchange code not found or already used.",
        )

    if not exchange_code_obj.result_nonce_hash or not secrets.compare_digest(
        exchange_code_obj.result_nonce_hash,
        _sha256(result_nonce),
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OAuth result binding mismatch.",
        )

    if datetime.now(timezone.utc) > exchange_code_obj.expires_at:
        await db.delete(exchange_code_obj)
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Exchange code has expired.",
        )

    tokens = TokenResponse(
        access_token=exchange_code_obj.access_token,
        refresh_token=exchange_code_obj.refresh_token,
    )

    await db.delete(exchange_code_obj)
    await db.commit()

    return tokens


async def consume_oauth_state(db: AsyncSession, state: str) -> None:
    state_hash = _sha256(state)
    now = datetime.now(timezone.utc)
    await db.execute(
        OAuthConsumedState.__table__.delete().where(
            OAuthConsumedState.expires_at <= now
        )
    )
    existing = await db.get(OAuthConsumedState, state_hash)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OAuth state has already been used.",
        )
    db.add(
        OAuthConsumedState(
            state_hash=state_hash,
            expires_at=now + OAUTH_STATE_TTL,
        )
    )
    await db.commit()


async def disconnect_github(db: AsyncSession, current_user: User) -> UserRead:
    if current_user.github_id is None and not current_user.github_token_encrypted:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No GitHub account is linked to your profile.",
        )

    if current_user.password_hash is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Set a password before disconnecting GitHub to avoid losing account access.",
        )

    github_token = None
    if current_user.github_token_encrypted:
        github_token = decrypt_github_token(current_user.github_token_encrypted)

    if github_token:
        await github_service.revoke_oauth_token(github_token)

    current_user.github_id = None
    current_user.github_token_encrypted = None
    updated_user = await repository.update_user(db, current_user)
    await db.commit()
    await db.refresh(updated_user)
    return UserRead.model_validate(updated_user)



async def login(db: AsyncSession, data: LoginRequest) -> tuple[TokenResponse, UserRead]:
    errors = []
    if not data.username or not data.username.strip():
        errors.append({
            "type": "missing",
            "loc": ["body", "username"],
            "msg": "Field required",
            "input": data.username
        })
    if not data.password or not data.password.strip():
        errors.append({
            "type": "missing",
            "loc": ["body", "password"],
            "msg": "Field required",
            "input": data.password
        })

    if errors:
        raise RequestValidationError(errors=errors)

    user = await repository.get_by_username(db, data.username)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
        )

    if user.password_hash is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This account uses GitHub authentication. Use the GitHub login button.",
        )

    if not verify_password(data.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
        )

    tokens = await _issue_tokens(db, user)
    return tokens, UserRead.model_validate(user)


async def refresh_access_token(db: AsyncSession, refresh_token: str) -> str:
    try:
        payload = decode_token(refresh_token)
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token is invalid or expired.",
        )

    if payload.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token type invalid.",
        )

    refresh_row = await repository.get_valid(db, refresh_token)
    if not refresh_row:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has been revoked or does not exist.",
        )

    subject: str = payload.get("sub", "")
    try:
        user_id = uuid.UUID(subject)
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token payload.",
        ) from exc
    user = await repository.get_by_id(db, user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found.",
        )
    return create_access_token(subject=str(user.id), role=user.role.value)


async def logout(db: AsyncSession, refresh_token: str) -> None:
    revoked = await repository.revoke(db, refresh_token)
    if not revoked:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or already revoked refresh token.",
        )


async def update_profile(db: AsyncSession, user: User, update_data: UserUpdate) -> UserRead:
    if update_data.username is not None and update_data.username != user.username:
        _validate_username(update_data.username)
        existing = await repository.get_by_username(db, update_data.username)
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Username already taken.",
            )
        user.username = update_data.username

    try:
        updated_user = await repository.update_user(db, user)
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username already taken.",
        ) from exc
    await db.refresh(updated_user)
    return UserRead.model_validate(updated_user)


async def upload_profile_picture(
    db: AsyncSession,
    user: User,
    file: UploadFile,
) -> UserRead:
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A file name is required for upload.",
        )

    if file.content_type is None or not file.content_type.startswith("image/"):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only image uploads are supported.",
        )

    # 1. Enforce max file size: 5 MB and read in chunks to prevent memory exhaustion (DoS)
    MAX_FILE_SIZE = 5 * 1024 * 1024
    size = 0
    content = bytearray()
    while True:
        chunk = await file.read(8192)
        if not chunk:
            break
        size += len(chunk)
        if size > MAX_FILE_SIZE:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="File size exceeds the maximum limit of 5MB.",
            )
        content.extend(chunk)

    image_bytes = bytes(content)

    # 2. Validate file structure/signature (magic numbers) to prevent mime-type spoofing
    if len(image_bytes) < 12:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File content is too short to be a valid image.",
        )

    detected_suffix = None
    if image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        detected_suffix = ".png"
    elif image_bytes.startswith(b"\xff\xd8\xff"):
        detected_suffix = ".jpg"
    elif image_bytes.startswith(b"GIF87a") or image_bytes.startswith(b"GIF89a"):
        detected_suffix = ".gif"
    elif image_bytes.startswith(b"RIFF") and image_bytes[8:12] == b"WEBP":
        detected_suffix = ".webp"

    if not detected_suffix:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid image format. The file content does not match allowed image signatures.",
        )

    allowed_extensions = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
    suffix = Path(file.filename).suffix.lower()
    if suffix not in allowed_extensions:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File extension must be one of: .jpg, .jpeg, .png, .gif, .webp",
        )

    is_jpeg_match = (detected_suffix == ".jpg" and suffix in {".jpg", ".jpeg"})
    if detected_suffix != suffix and not is_jpeg_match:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File extension '{suffix}' does not match detected image format '{detected_suffix}'.",
        )

    storage_dir = Path(settings.PROFILE_PICTURE_DIR)
    await anyio.to_thread.run_sync(lambda: storage_dir.mkdir(parents=True, exist_ok=True))

    new_filename = f"{user.id}{suffix}"
    destination = storage_dir / new_filename
    temporary = storage_dir / f".{user.id}{suffix}.upload"
    backup = storage_dir / f".{user.id}{suffix}.backup"

    def cleanup_old_files():
        for ext in allowed_extensions:
            old_path = storage_dir / f"{user.id}{ext}"
            if old_path.is_file() and old_path != destination:
                old_path.unlink(missing_ok=True)

    def install_file() -> None:
        temporary.unlink(missing_ok=True)
        backup.unlink(missing_ok=True)
        temporary.write_bytes(image_bytes)
        if destination.exists():
            destination.replace(backup)
        temporary.replace(destination)

    def restore_file() -> None:
        temporary.unlink(missing_ok=True)
        destination.unlink(missing_ok=True)
        if backup.exists():
            backup.replace(destination)

    try:
        await anyio.to_thread.run_sync(install_file)
    except OSError as exc:
        logger.exception("Could not store profile picture for user %s", user.id)
        try:
            await anyio.to_thread.run_sync(restore_file)
        except OSError:
            logger.exception("Could not restore profile picture for user %s", user.id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Profile picture could not be stored.",
        ) from exc

    user.profile_picture_url = f"{settings.API_V1_STR}/auth/users/{user.id}/profile-picture?v={int(time.time())}"
    try:
        updated_user = await repository.update_user(db, user)
        await db.commit()
    except Exception as exc:
        await db.rollback()
        try:
            await anyio.to_thread.run_sync(restore_file)
        except OSError:
            logger.exception("Could not restore profile picture for user %s", user.id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Profile picture could not be saved.",
        ) from exc

    await anyio.to_thread.run_sync(lambda: backup.unlink(missing_ok=True))
    await anyio.to_thread.run_sync(cleanup_old_files)
    await db.refresh(updated_user)
    return UserRead.model_validate(updated_user)


def resolve_profile_picture_path(user: User) -> tuple[Path, str | None]:
    if not user.profile_picture_url:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Profile picture not set.",
        )

    storage_dir = Path(settings.PROFILE_PICTURE_DIR)
    allowed_extensions = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
    
    path = None
    for ext in allowed_extensions:
        candidate = storage_dir / f"{user.id}{ext}"
        if candidate.is_file():
            path = candidate
            break

    if not path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Profile picture file not found.",
        )

    mime_type, _ = mimetypes.guess_type(str(path))
    return path, mime_type


async def update_password(
    db: AsyncSession,
    user: User,
    passwords: PasswordUpdate,
) -> AuthMessage:
    if user.password_hash is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "This account uses GitHub authentication implicitly. "
                "Please set a password first or continue using GitHub."
            ),
        )

    if not verify_password(passwords.current_password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect current password.",
        )

    _validate_strong_password(passwords.new_password)
    user.password_hash = hash_password(passwords.new_password)
    await repository.update_user(db, user)
    await repository.delete_all_for_user(db, user.id)
    await db.commit()
    return AuthMessage(
        detail=(
            "Password successfully updated. All sessions have been revoked. "
            "Please log in again."
        )
    )


async def get_profile_picture_path_by_user_id(
    db: AsyncSession,
    user_id: uuid.UUID,
) -> tuple[Path, str | None]:
    user = await _get_user_by_id(db, user_id)
    return resolve_profile_picture_path(user)


async def _get_user_by_id(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    not_found_status: int = status.HTTP_404_NOT_FOUND,
) -> User:
    user = await repository.get_by_id(db, user_id)
    if not user:
        raise HTTPException(
            status_code=not_found_status,
            detail="User not found.",
        )
    return user
