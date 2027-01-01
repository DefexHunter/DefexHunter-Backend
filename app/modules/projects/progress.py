"""Live state of analysis steps running in this process.

Finished results are stored in the database. This adds what the database does not
hold: which steps are running now, how far they are, and why the last run failed.
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal
from weakref import WeakValueDictionary

from fastapi import HTTPException

from app.modules.projects.events import project_changed

logger = logging.getLogger(__name__)

UNEXPECTED_ERROR = "An unexpected error occurred."

Step = Literal["metrics", "ml", "risk"]

NOTIFY_INTERVAL_SECONDS = 0.5


class StepProgress:
    def __init__(self, project_id: uuid.UUID) -> None:
        self.done = 0
        self.total = 0
        self._project_id = project_id
        self._loop = asyncio.get_running_loop()
        self._timer: asyncio.TimerHandle | None = None
        self._task: asyncio.Task | None = None
        self._finished = False

    def update(self, done: int, total: int) -> None:
        """Record progress. Safe to call from a worker thread."""
        self.done, self.total = done, total
        self._loop.call_soon_threadsafe(self._schedule)

    @property
    def percent(self) -> int:
        # 100 is reserved for saved results.
        return min(99, self.done * 100 // self.total) if self.total else 0

    def finish(self) -> None:
        self._finished = True
        if self._timer:
            self._timer.cancel()

    def _schedule(self) -> None:
        if self._timer is None and not self._finished:
            self._timer = self._loop.call_later(NOTIFY_INTERVAL_SECONDS, self._notify)

    def _notify(self) -> None:
        self._timer = None
        self._task = self._loop.create_task(project_changed(self._project_id))


_running: dict[tuple[uuid.UUID, Step], list[StepProgress]] = {}
_failures: dict[tuple[uuid.UUID, Step], tuple[str, str]] = {}


_locks: WeakValueDictionary[tuple[uuid.UUID, Step], asyncio.Lock] = WeakValueDictionary()


def step_lock(project_id: uuid.UUID, step: Step) -> asyncio.Lock:
    """Serialize a step, so that several open pages do not compute it at once."""
    return _locks.setdefault((project_id, step), asyncio.Lock())


def running_step(project_id: uuid.UUID, step: Step) -> StepProgress | None:
    runs = _running.get((project_id, step))
    return runs[-1] if runs else None


def step_failure(project_id: uuid.UUID, step: Step, commit_sha: str) -> str | None:
    """Return why the last run failed, if it ran for this commit."""
    failed_commit, message = _failures.get((project_id, step), (None, None))
    return message if failed_commit == commit_sha else None


def clear_failure(project_id: uuid.UUID, step: Step) -> None:
    """Forget a failure once the step's inputs have changed."""
    _failures.pop((project_id, step), None)


@asynccontextmanager
async def track_step(
    project_id: uuid.UUID,
    step: Step,
    commit_sha: str,
) -> AsyncIterator[StepProgress]:
    """Show a step as running while the block executes, and remember a failure."""
    key = (project_id, step)
    progress = StepProgress(project_id)
    _running.setdefault(key, []).append(progress)
    _failures.pop(key, None)
    try:
        await project_changed(project_id)
        yield progress
    except HTTPException as exc:
        # 404 and 409 mean the inputs are not ready yet, which is not a failure.
        if exc.status_code not in (404, 409):
            # Server errors may quote internal exceptions, which are already logged.
            message = UNEXPECTED_ERROR if exc.status_code >= 500 else str(exc.detail)
            _failures[key] = (commit_sha, message)
        raise
    except Exception:
        # The message may hold internal details, so it only goes to the log.
        logger.exception("Step %s failed for project %s", step, project_id)
        _failures[key] = (commit_sha, UNEXPECTED_ERROR)
        raise
    finally:
        progress.finish()
        _running[key].remove(progress)
        if not _running[key]:
            del _running[key]
        await project_changed(project_id)
