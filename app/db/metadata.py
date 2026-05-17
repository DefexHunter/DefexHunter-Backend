"""Central metadata registration for ORM models."""

from app.modules.auth.models import EmailVerification, RefreshToken, User  # noqa: F401
from app.modules.metrics.models import FileMetrics  # noqa: F401
from app.modules.projects.models import Project  # noqa: F401
from app.modules.scans.models import ScanAnalysis  # noqa: F401
