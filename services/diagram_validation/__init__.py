"""
Diagram Validation Service

This service provides validation, analysis, and risk assessment for UML diagrams
in various formats (PlantUML, Mermaid, XMI).
"""

__version__ = "1.0.0"
__author__ = "DefexHunter Team"

from services.diagram_validation.routes.routes import router

__all__ = ["router"]