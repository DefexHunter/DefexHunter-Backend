"""Central metadata registration for ORM models."""

from services.auth.models.email_verification import EmailVerification  # noqa: F401
from services.auth.models.refresh_token import RefreshToken  # noqa: F401
from services.auth.models.user import User  # noqa: F401
from app.modules.scans.models import ScanAnalysis  # noqa: F401
from services.project.models.file_metrics import FileMetrics  # noqa: F401
from services.project.models.project import Project  # noqa: F401
