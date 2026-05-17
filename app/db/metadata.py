"""Central metadata registration for ORM models."""

from app.modules.auth.models import EmailVerification, RefreshToken, User  # noqa: F401
from app.modules.scans.models import ScanAnalysis  # noqa: F401
from services.project.models.file_metrics import FileMetrics  # noqa: F401
from services.project.models.project import Project  # noqa: F401
