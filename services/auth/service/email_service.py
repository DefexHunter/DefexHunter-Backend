"""Email delivery service — wraps fastapi-mail."""

from __future__ import annotations

import logging

from fastapi_mail import FastMail, MessageSchema, ConnectionConfig, MessageType

from app.core.config import settings

logger = logging.getLogger(__name__)

# Lazily initialised — built on first send so the app starts cleanly even
# when MAIL_* env vars are not yet configured (e.g. during tests / CI).
_mailer: FastMail | None = None


def _get_mailer() -> FastMail:
    global _mailer
    if _mailer is None:
        conf = ConnectionConfig(
            MAIL_USERNAME=settings.MAIL_USERNAME,
            MAIL_PASSWORD=settings.MAIL_PASSWORD,
            MAIL_FROM=settings.MAIL_FROM,
            MAIL_PORT=settings.MAIL_PORT,
            MAIL_SERVER=settings.MAIL_SERVER,
            MAIL_FROM_NAME=settings.MAIL_FROM_NAME,
            MAIL_STARTTLS=settings.MAIL_STARTTLS,
            MAIL_SSL_TLS=settings.MAIL_SSL_TLS,
            USE_CREDENTIALS=True,
            VALIDATE_CERTS=True,
        )
        _mailer = FastMail(conf)
    return _mailer


async def send_otp_email(email: str, otp: str) -> None:
    """Send a signup OTP to the given email address."""
    try:
        body = (
            f"<h2>Verify your DefexHunter account</h2>"
            f"<p>Your one-time verification code is:</p>"
            f"<h1 style='letter-spacing:6px'>{otp}</h1>"
            f"<p>This code expires in {settings.OTP_EXPIRE_MINUTES} minutes.</p>"
            f"<p>If you did not request this, you can safely ignore this email.</p>"
        )
        message = MessageSchema(
            subject="DefexHunter — Email Verification Code",
            recipients=[email],
            body=body,
            subtype=MessageType.html,
        )
        await _get_mailer().send_message(message)
        logger.info("OTP email sent to %s", email)
    except Exception:
        logger.exception("Failed to send OTP email to %s", email)
        raise
