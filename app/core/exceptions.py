class AppError(Exception):
    """Base application error."""


class NotFoundError(AppError):
    """Raised when an entity cannot be found."""
