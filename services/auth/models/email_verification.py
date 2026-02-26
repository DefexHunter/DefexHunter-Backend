"""Pending email signup verifications.

One row is created when a user starts the signup flow.
It is deleted as soon as the OTP is verified successfully,
or when a new OTP is requested for the same email (overwrite).
"""

from datetime import datetime, timezone

from sqlalchemy import String, DateTime
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class EmailVerification(Base):
    __tablename__ = "email_verifications"

    # email is the primary key — one pending verification per address
    email: Mapped[str] = mapped_column(String(320), primary_key=True, nullable=False)

    # SHA-256 hex digest of the 6-digit OTP — raw code is never stored
    otp_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    # user profile data supplied at signup — kept here until OTP is verified
    first_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    last_name: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # hashed password supplied at signup — kept here until OTP is verified
    password_hash: Mapped[str] = mapped_column(String(128), nullable=False)

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<EmailVerification email={self.email} expires_at={self.expires_at}>"

