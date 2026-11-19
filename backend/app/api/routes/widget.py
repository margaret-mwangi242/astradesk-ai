"""Public website chat widget.

Two parts:
* Static assets served from the backend origin: `/widget/loader.js` (the
  embed script site owners paste) and `/widget/frame` (the chat UI, loaded in an
  iframe). Because the chat runs inside an iframe on *our* origin, the API calls
  below are same-origin: no CORS opening is needed and the host page cannot read
  the conversation.
* Unauthenticated JSON API under `/api/public/widget/{token}`. Visitors get a
  signed session token scoped to exactly one conversation on one channel.

Abuse controls: per-IP and per-session rate limits, message length limits,
disconnected channels refuse traffic, `frame-ancestors` CSP restricts which
sites may embed the chat (configured per channel).
"""

from datetime import datetime
from html import escape
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Request, status
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import DbSession
from app.core.ratelimit import widget_messages_ip, widget_messages_session, widget_sessions
from app.core.security import create_widget_session_token, decode_widget_session_token
from app.models import Channel, Conversation, Message, Workspace
from app.services import conversations as svc

STATIC_DIR = Path(__file__).resolve().parents[2] / "widget"

api = APIRouter(prefix="/api/public/widget/{token}", tags=["public-widget"])
assets = APIRouter(prefix="/widget", tags=["public-widget"], include_in_schema=False)


# --------------------------------------------------------------------------- schemas


class WidgetConfig(BaseModel):
    business_name: str
    channel_name: str
    greeting: str
    online: bool


class SessionStart(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    email: EmailStr | None = None


class SessionOut(BaseModel):
    session_token: str
    conversation_id: UUID


class VisitorMessage(BaseModel):
    content: str = Field(min_length=1, max_length=2000)


class PublicMessage(BaseModel):
    id: UUID
    role: str  # customer | assistant | agent
    content: str
    created_at: datetime


class SendResult(BaseModel):
    messages: list[PublicMessage]


# --------------------------------------------------------------------------- helpers


def _client_ip(request: Request) -> str:
    # NOTE: behind a reverse proxy, configure uvicorn --proxy-headers so this is the real client IP.
    return request.client.host if request.client else "unknown"


def _channel_by_token(db: Session, token: str) -> Channel:
    ch = db.scalar(select(Channel).where(Channel.public_token == token, Channel.type == "website"))
    if ch is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Chat not found")
    return ch


def _require_online(ch: Channel) -> None:
    if ch.status != "connected":
        raise HTTPException(status.HTTP_409_CONFLICT, "Chat is currently unavailable")


def _session_conversation(db: Session, ch: Channel, session: str | None) -> Conversation:
    invalid = HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired chat session")
    if not session:
        raise invalid
    decoded = decode_widget_session_token(session)
    if decoded is None:
        raise invalid
    conv_id, channel_id = decoded
    if channel_id != ch.id:
        raise invalid
    conv = db.scalar(
        select(Conversation).where(
            Conversation.id == conv_id,
            Conversation.channel_id == ch.id,
            Conversation.workspace_id == ch.workspace_id,
        )
    )
    if conv is None:
        raise invalid
    return conv


def _public(m: Message) -> PublicMessage:
    role = {"contact": "customer", "ai": "assistant", "agent": "agent"}[m.sender_type]
    return PublicMessage(id=m.id, role=role, content=m.content, created_at=m.created_at)


def _visible_messages(db: Session, conv: Conversation, after: datetime | None = None) -> list[PublicMessage]:
    stmt = (
        select(Message)
        .where(
            Message.conversation_id == conv.id,
            Message.is_private.is_(False),
            Message.message_type.in_(("incoming", "outgoing")),
        )
        .order_by(Message.created_at)
    )
    if after is not None:
        stmt = stmt.where(Message.created_at > after)
    return [_public(m) for m in db.scalars(stmt.limit(200)).all()]


SessionHeader = Annotated[str | None, Header(alias="X-Widget-Session")]


# --------------------------------------------------------------------------- public API


@api.get("/config", response_model=WidgetConfig)
def widget_config(token: str, db: DbSession):
    ch = _channel_by_token(db, token)
    ws = db.get(Workspace, ch.workspace_id)
    assistant = svc.get_assistant(db, ch.workspace_id)
    return WidgetConfig(
        business_name=ws.name,
        channel_name=ch.name,
        greeting=assistant.greeting_message if assistant else "Hi! How can we help?",
        online=ch.status == "connected",
    )


@api.post("/sessions", response_model=SessionOut, status_code=status.HTTP_201_CREATED)
def start_session(token: str, payload: SessionStart, request: Request, db: DbSession):
    ch = _channel_by_token(db, token)
    _require_online(ch)
    ip_key = f"{_client_ip(request)}"
    if widget_sessions.is_blocked(ip_key):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many new chats. Please try again later.")
    widget_sessions.hit(ip_key)

    ws = db.get(Workspace, ch.workspace_id)
    name = (payload.name or "").strip() or "Website visitor"
    conv = svc.start_conversation(db, ws, ch, name)
    if payload.email:
        conv.contact.email = payload.email.lower()
    db.commit()
    return SessionOut(session_token=create_widget_session_token(conv.id, ch.id), conversation_id=conv.id)


@api.post("/messages", response_model=SendResult, status_code=status.HTTP_201_CREATED)
def send_message(token: str, payload: VisitorMessage, request: Request, db: DbSession, session: SessionHeader = None):
    ch = _channel_by_token(db, token)
    _require_online(ch)
    conv = _session_conversation(db, ch, session)

    ip_key, conv_key = _client_ip(request), str(conv.id)
    if widget_messages_ip.is_blocked(ip_key) or widget_messages_session.is_blocked(conv_key):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "You're sending messages too quickly.")
    widget_messages_ip.hit(ip_key)
    widget_messages_session.hit(conv_key)

    ws = db.get(Workspace, ch.workspace_id)
    # Relationship needed by request_human() for notification titles.
    _ = conv.contact
    previous = _visible_messages(db, conv)
    last_seen = previous[-1].created_at if previous else None
    svc.handle_incoming(db, ws, conv, payload.content.strip())
    db.commit()
    return SendResult(messages=_visible_messages(db, conv, after=last_seen))


@api.get("/messages", response_model=SendResult)
def list_messages(token: str, db: DbSession, session: SessionHeader = None, after: datetime | None = None):
    ch = _channel_by_token(db, token)
    conv = _session_conversation(db, ch, session)
    return SendResult(messages=_visible_messages(db, conv, after))


# --------------------------------------------------------------------------- static assets


def _frame_ancestors(ch: Channel | None) -> str:
    origins = list((ch.config or {}).get("allowed_origins", [])) if ch else []
    return " ".join(origins) if origins else "*"


@assets.get("/loader.js")
def loader_js():
    return FileResponse(
        STATIC_DIR / "loader.js",
        media_type="application/javascript",
        headers={"Cache-Control": "public, max-age=300", "X-Content-Type-Options": "nosniff"},
    )


@assets.get("/frame.js")
def frame_js():
    return FileResponse(
        STATIC_DIR / "frame.js",
        media_type="application/javascript",
        headers={"Cache-Control": "public, max-age=300", "X-Content-Type-Options": "nosniff"},
    )


@assets.get("/frame", response_class=HTMLResponse)
def frame(db: DbSession, token: str = ""):
    ch = db.scalar(select(Channel).where(Channel.public_token == token, Channel.type == "website")) if token else None
    html = (STATIC_DIR / "frame.html").read_text(encoding="utf-8")
    csp = (
        "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; "
        f"img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors {_frame_ancestors(ch)}"
    )
    return HTMLResponse(
        html,
        status_code=200 if ch else 404,
        headers={"Content-Security-Policy": csp, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"},
    )


@assets.get("/demo", response_class=HTMLResponse)
def demo_page(db: DbSession, token: str = ""):
    """A fictional storefront page that embeds the widget, for testing."""
    ch = _channel_by_token(db, token)
    ws = db.get(Workspace, ch.workspace_id)
    safe_token = escape(token, quote=True)
    body = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Demo store</title>
<style>body{{font-family:system-ui,sans-serif;max-width:720px;margin:40px auto;padding:0 16px;color:#222}}
.note{{background:#fff4dc;padding:10px 14px;border-radius:8px}}</style></head><body>
<p class="note">Test page for <strong>{escape(ws.name)}</strong>'s chat widget. This is not a real store.</p>
<h1>{escape(ws.name)}</h1><p>Use the chat bubble in the bottom-right corner to talk to the assistant.</p>
<script src="/widget/loader.js" data-astradesk-token="{safe_token}" async></script>
</body></html>"""
    return HTMLResponse(body, headers={"X-Content-Type-Options": "nosniff"})
