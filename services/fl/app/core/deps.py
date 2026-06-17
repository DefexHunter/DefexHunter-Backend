"""FastAPI dependencies for the FL service.

The fuzzy inference engine is built per-request inside the route handler
directly, so no shared dependency is needed here.  This module is kept
as a placeholder for future dependencies (e.g. auth, rate-limiting).
"""
