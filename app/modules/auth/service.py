"""Authentication and profile service logic."""

import mimetypes
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException, UploadFile, status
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
from app.modules.auth.models import OAuthExchangeCode, User, UserRole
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


def _validate_strong_password(password: str) -> None:
    if not _STRONG_PASSWORD_RE.match(password):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Password must be at least 8 characters and include "
                "uppercase, lowercase, digit, and special character."
            ),
        )


def _validate_username(username: str) -> None:
    if not _USERNAME_RE.match(username):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Username must be 3-64 characters and may only contain "
                "letters, digits, underscores, and hyphens."
            ),
        )


def get_github_auth_url_and_state() -> tuple[str, str]:
    state = generate_state()
    url = github_service.get_github_auth_url(state=state)
    return url, state



async def _issue_tokens(db: AsyncSession, user: User) -> TokenResponse:
    access = create_access_token(subject=str(user.id), role=user.role.value)
    refresh, expires_at = create_refresh_token(subject=str(user.id))

    await repository.delete_all_for_user(db, user.id)
    await repository.create(db, token=refresh, user_id=user.id, expires_at=expires_at)
    await db.commit()

    return TokenResponse(access_token=access, refresh_token=refresh)


async def signup(db: AsyncSession, data: SignupRequest) -> tuple[TokenResponse, UserRead]:
    _validate_username(data.username)
    _validate_strong_password(data.password)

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
) -> tuple[TokenResponse, UserRead]:
    github_access_token = await github_service.exchange_code_for_token(code)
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
) -> UserRead:
    if current_user.github_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A GitHub account is already linked to your profile.",
        )

    github_access_token = await github_service.exchange_code_for_token(
        code,
        redirect_uri=settings.GITHUB_REDIRECT_URI,
    )
    github_user = await github_service.get_github_user(github_access_token)
    github_id: int = github_user["github_id"]

    existing = await repository.get_by_github_id(db, github_id)
    if existing:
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
    url = github_service.get_github_connect_url(state=state)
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
) -> UserRead:
    user = await _get_user_by_id(db, user_id)
    return await connect_github(db, user, code)


def get_optional_github_token(user: User) -> str | None:
    if not user.github_token_encrypted:
        return None
    return decrypt_github_token(user.github_token_encrypted)


async def create_exchange_code(
    db: AsyncSession,
    access_token: str,
    refresh_token: str,
) -> str:
    code = uuid.uuid4()
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=1)

    exchange_code_obj = OAuthExchangeCode(
        code=code,
        access_token=access_token,
        refresh_token=refresh_token,
        expires_at=expires_at,
    )
    db.add(exchange_code_obj)
    await db.commit()
    return str(code)


async def exchange_temp_code(db: AsyncSession, code_str: str) -> TokenResponse:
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



async def login(db: AsyncSession, data: LoginRequest) -> tuple[TokenResponse, UserRead]:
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
    user = await repository.get_by_id(db, uuid.UUID(subject))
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

    if update_data.profile_picture_url is not None:
        user.profile_picture_url = update_data.profile_picture_url

    updated_user = await repository.update_user(db, user)
    await db.commit()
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

    allowed_extensions = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
    suffix = Path(file.filename).suffix.lower() or ".bin"
    if suffix not in allowed_extensions:
        suffix = ".png"

    storage_dir = Path(settings.PROFILE_PICTURE_DIR)
    storage_dir.mkdir(parents=True, exist_ok=True)

    new_filename = f"{user.id}{suffix}"
    destination = storage_dir / new_filename

    if user.profile_picture_url:
        old_path = storage_dir / Path(user.profile_picture_url).name
        if old_path.is_file() and old_path != destination:
            old_path.unlink(missing_ok=True)

    content = await file.read()
    destination.write_bytes(content)

    user.profile_picture_url = f"/profile_pictures/{new_filename}"
    updated_user = await repository.update_user(db, user)
    await db.commit()
    await db.refresh(updated_user)
    return UserRead.model_validate(updated_user)


def resolve_profile_picture_path(user: User) -> tuple[Path, str | None]:
    if not user.profile_picture_url:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Profile picture not set.",
        )

    filename = Path(user.profile_picture_url).name
    storage_dir = Path(settings.PROFILE_PICTURE_DIR)
    path = storage_dir / filename
    if not path.is_file():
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
