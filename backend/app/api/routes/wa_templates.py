"""WhatsApp message templates: list, sync from Meta, send in a conversation, start a new conversation."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.api.deps import DbSession, WorkspaceCtx, get_scoped
from app.api.routes.conversations import detail, load_conversation
from app.core.ratelimit import template_sends
from app.models import Channel, Contact, Conversation, Message, Notification, WhatsAppTemplate
from app.schemas.conversation import ConversationDetail, MessageOut, TemplateOut, TemplateSend, WhatsAppStart
from app.services import conversations as svc
from app.services import wa_templates
from app.services import whatsapp as wa

router = APIRouter(prefix="/api/workspaces/{workspace_id}", tags=["whatsapp-templates"])


def _out(t: WhatsAppTemplate) -> TemplateOut:
    o = TemplateOut.model_validate(t)
    o.sendable, o.not_sendable_reason = wa_templates.is_sendable(t)
    return o


def _real_whatsapp(db, ctx, channel_id: UUID) -> Channel:
    ch = get_scoped(db, Channel, channel_id, ctx.id, "Channel")
    if ch.type != "whatsapp" or ch.is_mock:
        raise HTTPException(422, "Templates are only available on connected WhatsApp channels")
    return ch


def _template(db, ctx, channel: Channel, template_id: UUID) -> WhatsAppTemplate:
    t = db.scalar(
        select(WhatsAppTemplate).where(
            WhatsAppTemplate.id == template_id,
            WhatsAppTemplate.workspace_id == ctx.id,
            WhatsAppTemplate.channel_id == channel.id,
        )
    )
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Template not found for this channel")
    ok, reason = wa_templates.is_sendable(t)
    if not ok:
        raise HTTPException(422, reason)
    return t


def _rate_limit(ctx) -> None:
    key = str(ctx.id)
    if template_sends.is_blocked(key):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Template sending limit reached (60 per hour). Try again later.")
    template_sends.hit(key)


def _send(db, ctx, conv: Conversation, channel: Channel, contact: Contact, t: WhatsAppTemplate, values: dict) -> Message:
    try:
        text, components = wa_templates.render(t, values)
    except wa_templates.TemplateError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not contact.external_id:
        raise HTTPException(422, "This contact has no WhatsApp identity")
    _rate_limit(ctx)
    msg = svc.agent_reply(db, conv, ctx.user, text, is_private=False)
    msg.meta = {"template": {"name": t.name, "language": t.language, "category": t.category}}
    db.flush()
    try:
        msg.external_id = wa.send_template(channel.external_id, contact.external_id, t.name, t.language, components)
        msg.delivery_status = "sent"
    except wa.WhatsAppError as exc:
        msg.delivery_status = "failed"
        msg.delivery_error = str(exc)[:500]
        db.add(
            Notification(
                workspace_id=ctx.id,
                type="delivery_failed",
                title=f"WhatsApp template '{t.name}' to {contact.name} was not delivered",
                body=msg.delivery_error,
                conversation_id=conv.id,
            )
        )
    db.commit()
    db.refresh(msg)
    return msg


@router.get("/channels/{channel_id}/templates", response_model=list[TemplateOut])
def list_templates(channel_id: UUID, ctx: WorkspaceCtx, db: DbSession, sendable_only: bool = False):
    ch = _real_whatsapp(db, ctx, channel_id)
    rows = db.scalars(
        select(WhatsAppTemplate)
        .where(WhatsAppTemplate.channel_id == ch.id, WhatsAppTemplate.workspace_id == ctx.id)
        .order_by(WhatsAppTemplate.name, WhatsAppTemplate.language)
    ).all()
    out = [_out(t) for t in rows]
    return [t for t in out if t.sendable] if sendable_only else out


@router.post("/channels/{channel_id}/templates/sync")
def sync_templates(channel_id: UUID, ctx: WorkspaceCtx, db: DbSession):
    ctx.require_role("admin")
    ch = _real_whatsapp(db, ctx, channel_id)
    try:
        result = wa_templates.sync_channel(db, ch)
    except wa_templates.TemplateError as exc:
        raise HTTPException(422, str(exc)) from exc
    except wa.WhatsAppError as exc:
        raise HTTPException(502, f"WhatsApp: {exc}") from exc
    db.commit()
    return result


@router.post("/conversations/{conversation_id}/template", response_model=MessageOut, status_code=status.HTTP_201_CREATED)
def send_template_in_conversation(conversation_id: UUID, payload: TemplateSend, ctx: WorkspaceCtx, db: DbSession):
    """Send an approved template - works outside the 24-hour window. Meta charges per template message."""
    conv = load_conversation(db, ctx.id, conversation_id)
    if conv.channel.type != "whatsapp" or conv.channel.is_mock:
        raise HTTPException(422, "Templates can only be sent in WhatsApp conversations")
    t = _template(db, ctx, conv.channel, payload.template_id)
    return _send(db, ctx, conv, conv.channel, conv.contact, t, payload.parameters)


@router.post("/channels/{channel_id}/whatsapp/start", response_model=ConversationDetail, status_code=status.HTTP_201_CREATED)
def start_whatsapp_conversation(channel_id: UUID, payload: WhatsAppStart, ctx: WorkspaceCtx, db: DbSession):
    """Message a customer first, with an approved template. Requires the customer's opt-in."""
    if not payload.opt_in_confirmed:
        raise HTTPException(422, "WhatsApp requires the customer's opt-in before a business messages them first")
    ch = _real_whatsapp(db, ctx, channel_id)
    if ch.status != "connected":
        raise HTTPException(409, "Channel is disconnected")
    t = _template(db, ctx, ch, payload.template_id)
    key = payload.phone.lstrip("+")
    contact = db.scalar(select(Contact).where(Contact.workspace_id == ctx.id, Contact.external_id == key))
    if contact is None:
        contact = Contact(workspace_id=ctx.id, name=payload.contact_name.strip() or payload.phone, phone=payload.phone, external_id=key)
        db.add(contact)
        db.flush()
    conv = db.scalar(
        select(Conversation)
        .where(Conversation.channel_id == ch.id, Conversation.contact_id == contact.id)
        .order_by(Conversation.created_at.desc())
        .limit(1)
    )
    if conv is None:
        conv = Conversation(workspace_id=ctx.id, channel_id=ch.id, contact_id=contact.id, status="open", handled_by="human")
        db.add(conv)
        db.flush()
    conv.contact, conv.channel = contact, ch
    svc.add_activity(db, conv, f"{ctx.user.full_name} confirmed the customer opted in to WhatsApp messages")
    _send(db, ctx, conv, ch, contact, t, payload.parameters)
    db.expire_all()
    return detail(load_conversation(db, ctx.id, conv.id))
