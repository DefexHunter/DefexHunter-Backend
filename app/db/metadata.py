"""Central metadata registration for ORM models."""

from app.modules.auth.models import EmailVerification, RefreshToken, User  # noqa: F401
from app.modules.defect_prediction.models import DefectPredictionAnalysis  # noqa: F401
from app.modules.diagram_analysis.models import DiagramAnalysis  # noqa: F401
from app.modules.fuzzy_logic.models import FuzzyLogicAnalysis  # noqa: F401
from app.modules.metrics.models import FileMetrics  # noqa: F401
from app.modules.projects.models import Project  # noqa: F401
from app.modules.scans.models import ScanAnalysis  # noqa: F401
from app.modules.textual_analysis.models import RequirementAnalysis  # noqa: F401
