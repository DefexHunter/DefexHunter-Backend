"""In-process notifications that a project's workflow data changed.

Subscribers live in this process, like the scan tasks, so updates only reach
clients connected to the same worker. Call project_changed after committing.
"""

import asyncio
import logging
import uuid
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import select

from app.db.session import SessionLocal
from app.modules.projects.models import Project

logger = logging.getLogger(__name__)


class ProjectSubscription:
    """Collects changed project ids; repeated changes to one project are merged."""

    def __init__(self, only_project: uuid.UUID | None = None) -> None:
        self._only_project = only_project
        self._changed: set[uuid.UUID] = set()
        self._wakeup = asyncio.Event()

    def add(self, project_id: uuid.UUID) -> None:
        if self._only_project not in (None, project_id):
            return
        self._changed.add(project_id)
        self._wakeup.set()

    async def wait(self) -> set[uuid.UUID]:
        await self._wakeup.wait()
        self._wakeup.clear()
        changed, self._changed = self._changed, set()
        return changed


_subscriptions: dict[uuid.UUID, set[ProjectSubscription]] = defaultdict(set)


@contextmanager
def subscribe(
    user_id: uuid.UUID,
    only_project: uuid.UUID | None = None,
) -> Iterator[ProjectSubscription]:
    subscription = ProjectSubscription(only_project)
    _subscriptions[user_id].add(subscription)
    try:
        yield subscription
    finally:
        _subscriptions[user_id].discard(subscription)
        if not _subscriptions[user_id]:
            del _subscriptions[user_id]


async def project_changed(
    project_id: uuid.UUID | None,
    user_id: uuid.UUID | None = None,
) -> None:
    """Notify the project's owner. Pass user_id if the project was just deleted."""
    if project_id is None or not _subscriptions:
        return
    if user_id is None:
        try:
            async with SessionLocal() as db:
                user_id = await db.scalar(
                    select(Project.user_id).where(Project.id == project_id)
                )
        except Exception:
            # A missed notification must never fail the analysis that sent it.
            logger.exception("Could not notify about project %s", project_id)
            return
    for subscription in _subscriptions.get(user_id, ()):
        subscription.add(project_id)
