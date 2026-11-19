"""Server-Sent Event streams for live updates.

Clients use fetch() streaming (not EventSource) so credentials stay in headers.
Auth is checked with a short-lived DB session that is closed before streaming;
the dashboard stream re-checks membership periodically. Streams end after
MAX_STREAM_SECONDS and clients reconnect, which also keeps server shutdown fast.
"""

import asyncio
import time
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from app.api.deps import bearer
from app.core.events import bus, sse_format
from app.core.security import decode_access_token, decode_widget_session_token
from app.db.session import get_session_factory
from app.models import Channel, Conversation, WorkspaceMember

router = APIRouter(tags=["events"])

HEARTBEAT_SECONDS = 15
MEMBERSHIP_RECHECK_SECONDS = 60
MAX_STREAM_SECONDS = 300
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"}

Factory = Annotated[object, Depends(get_session_factory)]


def _is_member(factory, workspace_id: UUID, user_id: UUID) -> bool:
    with factory() as db:
        return (
            db.scalar(
                select(WorkspaceMember.id).where(
                    WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user_id
                )
            )
            is not None
        )


async def _stream(request: Request, key: str, recheck=None):
    sub = bus.subscribe(key)
    if sub is None:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many open live connections")

    async def gen():
        started = last_check = time.monotonic()
        try:
            yield sse_format("ready", {"retry_ms": 2000})
            while True:
                if await request.is_disconnected():
                    break
                now = time.monotonic()
                if now - started > MAX_STREAM_SECONDS:
                    yield sse_format("reconnect", {})
                    break
                if recheck and now - last_check > MEMBERSHIP_RECHECK_SECONDS:
                    last_check = now
                    if not await run_in_threadpool(recheck):
                        yield sse_format("revoked", {})
                        break
                try:
                    payload = await asyncio.wait_for(sub.queue.get(), timeout=HEARTBEAT_SECONDS)
                    yield sse_format(payload.get("type", "update"), payload)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            sub.close()

    return StreamingResponse(gen(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.get("/api/workspaces/{workspace_id}/events")
async def workspace_events(
    workspace_id: UUID,
    request: Request,
    factory: Factory,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
):
    user_id = decode_access_token(credentials.credentials) if credentials else None
    if user_id is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    if not await run_in_threadpool(_is_member, factory, workspace_id, user_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Workspace not found")
    return await _stream(request, f"ws:{workspace_id}", recheck=lambda: _is_member(factory, workspace_id, user_id))


def _widget_conversation(factory, token: str, session: str | None) -> UUID:
    decoded = decode_widget_session_token(session) if session else None
    if decoded is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired chat session")
    conv_id, channel_id = decoded
    with factory() as db:
        ok = db.scalar(
            select(Conversation.id)
            .join(Channel, Channel.id == Conversation.channel_id)
            .where(
                Conversation.id == conv_id,
                Channel.id == channel_id,
                Channel.public_token == token,
                Channel.type == "website",
            )
        )
    if ok is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired chat session")
    return conv_id


@router.get("/api/public/widget/{token}/events")
async def widget_events(
    token: str,
    request: Request,
    factory: Factory,
    session: Annotated[str | None, Header(alias="X-Widget-Session")] = None,
):
    conv_id = await run_in_threadpool(_widget_conversation, factory, token, session)
    return await _stream(request, f"conv:{conv_id}")
