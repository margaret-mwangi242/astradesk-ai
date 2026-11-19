"""Delivery of outgoing messages to external channels, and WhatsApp inbound processing."""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Channel, Contact, Conversation, Message, Notification, Workspace
from app.models._common import utcnow
from app.services import conversations as conv_svc
from app.services import whatsapp as wa

log = logging.getLogger(__name__)

STATUS_RANK = {"sent": 1, "delivered": 2, "read": 3, "played": 3}


def _last_customer_message_at(db: Session, conv: Conversation):
    return db.scalar(
        select(Message.created_at)
        .where(Message.conversation_id == conv.id, Message.message_type == "incoming")
        .order_by(Message.created_at.desc())
        .limit(1)
    )


def deliver(db: Session, msg: Message) -> None:
    """Send an outgoing public message on its conversation's external channel, if any. Caller commits.

    Website/test channels need nothing (the widget fetches messages). For WhatsApp the result is
    recorded on the message (`delivery_status`, `delivery_error`, `external_id`).
    """
    if msg.message_type != "outgoing" or msg.is_private:
        return
    conv = db.get(Conversation, msg.conversation_id)
    channel = db.get(Channel, conv.channel_id)
    if channel.type != "whatsapp" or channel.is_mock:
        return
    contact = db.get(Contact, conv.contact_id)

    def fail(reason: str) -> None:
        msg.delivery_status = "failed"
        msg.delivery_error = reason[:500]
        db.add(
            Notification(
                workspace_id=conv.workspace_id,
                type="delivery_failed",
                title=f"A WhatsApp message to {contact.name} was not delivered",
                body=reason[:500],
                conversation_id=conv.id,
            )
        )

    if not contact.external_id:
        fail("This contact has no WhatsApp identity")
        return
    if not wa.within_service_window(_last_customer_message_at(db, conv)):
        fail("Outside WhatsApp's 24-hour reply window; the customer must message first (templates not supported yet)")
        return
    try:
        msg.external_id = wa.send_text(channel.external_id, contact.external_id, msg.content)
        msg.delivery_status = "sent"
        msg.delivery_error = None
    except wa.WhatsAppError as exc:
        fail(str(exc))


def _find_channel(db: Session, phone_number_id: str) -> Channel | None:
    return db.scalar(
        select(Channel).where(
            Channel.type == "whatsapp",
            Channel.external_id == phone_number_id,
            Channel.is_mock.is_(False),
        )
    )


def _contact_for(db: Session, ws: Workspace, inbound: wa.InboundMessage) -> Contact:
    contact = db.scalar(
        select(Contact).where(Contact.workspace_id == ws.id, Contact.external_id == inbound.sender_key)
    )
    is_phone = not inbound.sender_key.startswith(wa.BSUID_PREFIX)
    if contact is None:
        contact = Contact(
            workspace_id=ws.id,
            name=(inbound.sender_name or (f"+{inbound.sender_key}" if is_phone else "WhatsApp user"))[:150],
            phone=f"+{inbound.sender_key}" if is_phone else None,
            external_id=inbound.sender_key,
        )
        db.add(contact)
        db.flush()
    elif inbound.sender_name and contact.name in (f"+{inbound.sender_key}", "WhatsApp user"):
        contact.name = inbound.sender_name[:150]
    return contact


def _conversation_for(db: Session, ws: Workspace, channel: Channel, contact: Contact) -> Conversation:
    conv = db.scalar(
        select(Conversation)
        .where(Conversation.channel_id == channel.id, Conversation.contact_id == contact.id)
        .order_by(Conversation.created_at.desc())
        .limit(1)
    )
    if conv is None:
        conv = Conversation(workspace_id=ws.id, channel_id=channel.id, contact_id=contact.id, status="open")
        db.add(conv)
        db.flush()
    conv.contact = contact
    conv.channel = channel
    return conv


def process_inbound(db: Session, inbound: wa.InboundMessage) -> str:
    """Handle one inbound WhatsApp message. Commits. Returns a short outcome for logging/tests."""
    channel = _find_channel(db, inbound.phone_number_id)
    if channel is None:
        return "unknown_number"
    if db.scalar(select(Message.id).where(Message.external_id == inbound.message_id)):
        return "duplicate"
    ws = db.get(Workspace, channel.workspace_id)
    try:
        contact = _contact_for(db, ws, inbound)
        conv = _conversation_for(db, ws, channel, contact)
        if inbound.text and channel.status == "connected":
            reply = conv_svc.handle_incoming(db, ws, conv, inbound.text[:5000], external_id=inbound.message_id)
        else:
            # Never drop a customer's message: store it and ask a human (no automatic reply).
            reply = None
            now = utcnow()
            db.add(
                Message(
                    workspace_id=ws.id,
                    conversation_id=conv.id,
                    message_type="incoming",
                    sender_type="contact",
                    content=inbound.text[:5000] if inbound.text else f"[{inbound.type} message - open WhatsApp to view]",
                    external_id=inbound.message_id,
                    meta={"whatsapp_type": inbound.type},
                    created_at=now,
                )
            )
            conv.last_message_at = now
            if conv.status in ("resolved", "snoozed"):
                conv.status = "open"
            reason = (
                "The WhatsApp channel is disconnected in AstraDesk, so the assistant didn't reply"
                if channel.status != "connected"
                else f"Customer sent a {inbound.type} message; the assistant can only read text"
            )
            conv_svc.request_human(db, conv, reason)
        db.flush()  # the unique index on external_id rejects concurrent duplicates here
        if reply is not None:
            deliver(db, reply)
        db.commit()
    except IntegrityError:
        db.rollback()
        return "duplicate"
    return "replied" if reply is not None else "stored"


def process_status(db: Session, update: wa.StatusUpdate) -> str:
    msg = db.scalar(select(Message).where(Message.external_id == update.message_id))
    if msg is None:
        return "unknown_message"
    if update.status == "failed":
        msg.delivery_status = "failed"
        msg.delivery_error = (update.error or "failed")[:500]
        conv = db.get(Conversation, msg.conversation_id)
        contact = db.get(Contact, conv.contact_id)
        db.add(
            Notification(
                workspace_id=msg.workspace_id,
                type="delivery_failed",
                title=f"A WhatsApp message to {contact.name} was not delivered",
                body=msg.delivery_error,
                conversation_id=conv.id,
            )
        )
    elif STATUS_RANK.get(update.status, 0) > STATUS_RANK.get(msg.delivery_status or "", 0) and msg.delivery_status != "failed":
        msg.delivery_status = update.status
    else:
        return "ignored"
    db.commit()
    return update.status
