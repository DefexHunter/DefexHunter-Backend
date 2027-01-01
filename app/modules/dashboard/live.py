"""Live dashboard updates over a WebSocket.

The client sends {"type": "auth", "token": "<access token>"} first, because
browsers cannot set headers on a WebSocket and a token in the URL would be logged.
Adding "project_id" limits the stream to that project.
The server then sends:
    {"type": "snapshot", "projects": [...]}           once
    {"type": "project_updated", "project": {...}}     when a project changes
    {"type": "project_deleted", "project_id": "..."}  when a project is removed
    {"type": "ping"}                                  when idle
"""

import asyncio
import logging
import time
import uuid

from fastapi import HTTPException, WebSocket, WebSocketDisconnect

from app.core.security import JWTError, decode_token
from app.db.session import SessionLocal
from app.modules.auth.dependencies import get_user_from_token
from app.modules.auth.models import User
from app.modules.dashboard.service import build_project_summary, list_dashboard_projects
from app.modules.projects import repository as project_repository
from app.modules.projects.events import ProjectSubscription, subscribe

logger = logging.getLogger(__name__)

AUTH_TIMEOUT_SECONDS = 10
PING_INTERVAL_SECONDS = 25
CLOSE_UNAUTHORIZED = 4401
CLOSE_INTERNAL_ERROR = 1011


async def stream_dashboard(websocket: WebSocket) -> None:
    await websocket.accept()
    try:
        authenticated = await _authenticate(websocket)
    except WebSocketDisconnect:
        return
    if authenticated is None:
        await websocket.close(CLOSE_UNAUTHORIZED)
        return
    user, expires_at, only_project = authenticated

    # Subscribe before the snapshot so changes made while it loads are not lost.
    with subscribe(user.id, only_project) as subscription:
        sender = asyncio.create_task(_send_updates(websocket, user, subscription, only_project))
        receiver = asyncio.create_task(_wait_for_disconnect(websocket))
        try:
            await asyncio.wait(
                {sender, receiver},
                timeout=max(0.0, expires_at - time.time()),
                return_when=asyncio.FIRST_COMPLETED,
            )
            client_left = receiver.done()
            failed = sender.done()
        finally:
            sender.cancel()
            receiver.cancel()
            results = await asyncio.gather(sender, receiver, return_exceptions=True)

    if client_left or isinstance(results[0], WebSocketDisconnect):
        return
    if failed:
        logger.error("Dashboard stream failed", exc_info=results[0])
        await websocket.close(CLOSE_INTERNAL_ERROR)
        return
    # The access token expired: the client refreshes it and reconnects.
    await websocket.close(CLOSE_UNAUTHORIZED)


async def _authenticate(websocket: WebSocket) -> tuple[User, float, uuid.UUID | None] | None:
    try:
        message = await asyncio.wait_for(websocket.receive_json(), AUTH_TIMEOUT_SECONDS)
        token = message["token"] if message["type"] == "auth" else None
        project_id = message.get("project_id")
        only_project = uuid.UUID(project_id) if project_id is not None else None
    except (TimeoutError, ValueError, KeyError, TypeError, AttributeError):
        return None
    if not isinstance(token, str):
        return None
    try:
        async with SessionLocal() as db:
            user = await get_user_from_token(token, db)
        expires_at = float(decode_token(token)["exp"])
    except (HTTPException, JWTError):
        return None
    return user, expires_at, only_project


async def _wait_for_disconnect(websocket: WebSocket) -> None:
    while (await websocket.receive())["type"] != "websocket.disconnect":
        pass


async def _send_updates(
    websocket: WebSocket,
    user: User,
    subscription: ProjectSubscription,
    only_project: uuid.UUID | None,
) -> None:
    async with SessionLocal() as db:
        if only_project is None:
            projects = (await list_dashboard_projects(db=db, current_user=user)).projects
        else:
            project = await project_repository.get_by_id(db, only_project, user.id)
            projects = (
                [await build_project_summary(db=db, current_user=user, project=project)]
                if project
                else []
            )
    await websocket.send_json(
        {"type": "snapshot", "projects": [p.model_dump(mode="json") for p in projects]}
    )

    while True:
        try:
            changed = await asyncio.wait_for(subscription.wait(), PING_INTERVAL_SECONDS)
        except TimeoutError:
            await websocket.send_json({"type": "ping"})
            continue
        for project_id in changed:
            async with SessionLocal() as db:
                project = await project_repository.get_by_id(db, project_id, user.id)
                if project is None:
                    message = {"type": "project_deleted", "project_id": str(project_id)}
                else:
                    summary = await build_project_summary(
                        db=db, current_user=user, project=project
                    )
                    message = {
                        "type": "project_updated",
                        "project": summary.model_dump(mode="json"),
                    }
            await websocket.send_json(message)
