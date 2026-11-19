from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import DbSession, WorkspaceCtx
from app.models import Channel, Conversation, Message
from app.schemas.conversation import (
    AgentReply,
    ConversationDetail,
    ConversationOut,
    ConversationUpdate,
    MessageOut,
    ReplyWindow,
    SimulateMessage,
    SimulateResult,
    SimulateStart,
)
from app.services import conversations as svc
from app.services import whatsapp as wa
from app.services.messaging import deliver

router = APIRouter(prefix="/workspaces/{workspace_id}/conversations", tags=["conversations"])


def load_conversation(db: Session, workspace_id: UUID, conversation_id: UUID) -> Conversation:
    conv = db.scalar(
        select(Conversation)
        .options(
            selectinload(Conversation.messages),
            selectinload(Conversation.contact),
            selectinload(Conversation.channel),
            selectinload(Conversation.assignee),
        )
        .where(Conversation.id == conversation_id, Conversation.workspace_id == workspace_id)
    )
    if conv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    return conv


def detail(conv: Conversation) -> ConversationDetail:
    out = ConversationDetail.model_validate(conv)
    if conv.channel.type == "whatsapp" and not conv.channel.is_mock:
        last_in = max((m.created_at for m in conv.messages if m.message_type == "incoming"), default=None)
        expires = last_in + wa.SERVICE_WINDOW if last_in else None
        out.reply_window = ReplyWindow(applies=True, open=wa.within_service_window(last_in), expires_at=expires)
    else:
        out.reply_window = ReplyWindow(applies=False, open=True, expires_at=None)
    return out


@router.get("", response_model=list[ConversationOut])
def list_conversations(
    ctx: WorkspaceCtx,
    db: DbSession,
    view: Literal["all", "needs_human", "ai", "human", "resolved", "mine"] = "all",
    channel_id: UUID | None = None,
    limit: int = Query(default=100, ge=1, le=500),
):
    stmt = (
        select(Conversation)
        .options(
            selectinload(Conversation.contact),
            selectinload(Conversation.channel),
            selectinload(Conversation.assignee),
        )
        .where(Conversation.workspace_id == ctx.id)
        .order_by(Conversation.last_message_at.desc())
        .limit(limit)
    )
    if view == "needs_human":
        stmt = stmt.where(Conversation.needs_human.is_(True), Conversation.status != "resolved")
    elif view == "ai":
        stmt = stmt.where(Conversation.handled_by == "ai", Conversation.status != "resolved")
    elif view == "human":
        stmt = stmt.where(Conversation.handled_by == "human", Conversation.status != "resolved")
    elif view == "resolved":
        stmt = stmt.where(Conversation.status == "resolved")
    elif view == "mine":
        stmt = stmt.where(Conversation.assignee_id == ctx.user.id, Conversation.status != "resolved")
    if channel_id:
        stmt = stmt.where(Conversation.channel_id == channel_id)
    convs = db.scalars(stmt).all()

    # Latest public message preview per conversation (single query).
    previews: dict[UUID, str] = {}
    if convs:
        ids = [c.id for c in convs]
        latest = (
            select(Message.conversation_id, func.max(Message.created_at).label("ts"))
            .where(Message.conversation_id.in_(ids), Message.message_type != "activity", Message.is_private.is_(False))
            .group_by(Message.conversation_id)
            .subquery()
        )
        rows = db.execute(
            select(Message.conversation_id, Message.content).join(
                latest, (Message.conversation_id == latest.c.conversation_id) & (Message.created_at == latest.c.ts)
            )
        ).all()
        previews = {cid: content[:140] for cid, content in rows}

    out = []
    for c in convs:
        item = ConversationOut.model_validate(c)
        item.last_message_preview = previews.get(c.id)
        out.append(item)
    return out


@router.get("/{conversation_id}", response_model=ConversationDetail)
def get_conversation(conversation_id: UUID, ctx: WorkspaceCtx, db: DbSession):
    return detail(load_conversation(db, ctx.id, conversation_id))


@router.patch("/{conversation_id}", response_model=ConversationDetail)
def update_conversation(conversation_id: UUID, payload: ConversationUpdate, ctx: WorkspaceCtx, db: DbSession):
    conv = load_conversation(db, ctx.id, conversation_id)
    if payload.handled_by is not None:
        svc.set_handler(db, conv, ctx.user, payload.handled_by)
    if payload.status is not None:
        svc.set_status(db, conv, ctx.user, payload.status)
    if "assignee_id" in payload.model_fields_set:
        try:
            svc.set_assignee(db, conv, ctx.user, payload.assignee_id)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    db.commit()
    db.expire_all()
    return detail(load_conversation(db, ctx.id, conversation_id))


@router.post("/{conversation_id}/messages", response_model=MessageOut, status_code=status.HTTP_201_CREATED)
def send_agent_message(conversation_id: UUID, payload: AgentReply, ctx: WorkspaceCtx, db: DbSession):
    """A team member replies (or adds a private note). Replying takes the conversation over from the AI."""
    conv = load_conversation(db, ctx.id, conversation_id)
    msg = svc.agent_reply(db, conv, ctx.user, payload.content, payload.is_private)
    db.commit()
    deliver(db, msg)  # no-op except for real external channels (WhatsApp)
    db.commit()
    db.refresh(msg)
    return msg


# --- Simulator: fictional customer messages through the real pipeline --------


def _default_test_channel(db: Session, workspace_id: UUID) -> Channel:
    ch = db.scalar(
        select(Channel)
        .where(Channel.workspace_id == workspace_id, Channel.type == "test")
        .order_by(Channel.created_at)
        .limit(1)
    )
    if ch is None:
        ch = Channel(workspace_id=workspace_id, type="test", name="Test chat (simulator)", is_mock=True)
        db.add(ch)
        db.flush()
    return ch


@router.post("/simulate", response_model=SimulateResult, status_code=status.HTTP_201_CREATED)
def simulate_start(payload: SimulateStart, ctx: WorkspaceCtx, db: DbSession):
    if payload.channel_id:
        channel = db.scalar(select(Channel).where(Channel.id == payload.channel_id, Channel.workspace_id == ctx.id))
        if channel is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Channel not found")
    else:
        channel = _default_test_channel(db, ctx.id)
    if channel.status != "connected":
        raise HTTPException(status.HTTP_409_CONFLICT, "Channel is disconnected")
    if not channel.is_mock and channel.type != "test" and channel.type != "website":
        raise HTTPException(422, "Use the test chat or a simulated channel; real WhatsApp messages come from customers")
    conv = svc.start_conversation(db, ctx.workspace, channel, payload.contact_name)
    reply = svc.handle_incoming(db, ctx.workspace, conv, payload.content)
    db.commit()
    reply_id = reply.id if reply else None
    db.expire_all()
    conv = load_conversation(db, ctx.id, conv.id)
    return SimulateResult(conversation=detail(conv), ai_reply=_find(conv, reply_id))


@router.post("/{conversation_id}/simulate", response_model=SimulateResult)
def simulate_message(conversation_id: UUID, payload: SimulateMessage, ctx: WorkspaceCtx, db: DbSession):
    conv = load_conversation(db, ctx.id, conversation_id)
    if conv.channel.status != "connected":
        raise HTTPException(status.HTTP_409_CONFLICT, "Channel is disconnected")
    reply = svc.handle_incoming(db, ctx.workspace, conv, payload.content)
    db.commit()
    reply_id = reply.id if reply else None
    db.expire_all()
    conv = load_conversation(db, ctx.id, conversation_id)
    return SimulateResult(conversation=detail(conv), ai_reply=_find(conv, reply_id))


def _find(conv: Conversation, msg_id):
    if msg_id is None:
        return None
    return next((MessageOut.model_validate(m) for m in conv.messages if m.id == msg_id), None)
