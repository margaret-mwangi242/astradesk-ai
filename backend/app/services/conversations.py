"""Conversation workflow: incoming messages, AI replies, human handover."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Assistant,
    Channel,
    Contact,
    Conversation,
    Message,
    Notification,
    ProductInquiry,
    User,
    Workspace,
    WorkspaceMember,
)
from app.models._common import utcnow
from app.services.ai.engine import ReplyEngine
from app.services.ai.providers import get_provider


def get_assistant(db: Session, workspace_id: UUID) -> Assistant | None:
    return db.scalar(
        select(Assistant).where(Assistant.workspace_id == workspace_id).order_by(Assistant.created_at).limit(1)
    )


def add_activity(db: Session, conv: Conversation, text: str) -> Message:
    msg = Message(
        workspace_id=conv.workspace_id,
        conversation_id=conv.id,
        message_type="activity",
        sender_type="system",
        content=text,
        is_private=True,
    )
    db.add(msg)
    return msg


def request_human(db: Session, conv: Conversation, reason: str) -> None:
    already = conv.needs_human
    conv.needs_human = True
    conv.handled_by = "human"
    conv.handover_reason = reason
    if conv.status == "resolved":
        conv.status = "open"
    if not already:
        add_activity(db, conv, f"Handed over to a human: {reason}")
        db.add(
            Notification(
                workspace_id=conv.workspace_id,
                type="handover",
                title=f"{conv.contact.name} needs a human response",
                body=reason,
                conversation_id=conv.id,
            )
        )


def start_conversation(db: Session, workspace: Workspace, channel: Channel, contact_name: str) -> Conversation:
    contact = Contact(workspace_id=workspace.id, name=contact_name)
    db.add(contact)
    db.flush()
    conv = Conversation(workspace_id=workspace.id, channel_id=channel.id, contact_id=contact.id, status="open")
    conv.contact = contact
    conv.channel = channel
    db.add(conv)
    db.flush()
    return conv


def handle_incoming(
    db: Session, workspace: Workspace, conv: Conversation, content: str, external_id: str | None = None
) -> Message | None:
    """Store a customer message and, if the AI is responsible, generate a reply.

    Returns the AI reply message, or None when no automatic reply was sent.
    Caller commits.
    """
    now = utcnow()
    db.add(
        Message(
            workspace_id=workspace.id,
            conversation_id=conv.id,
            message_type="incoming",
            sender_type="contact",
            content=content,
            external_id=external_id,
            created_at=now,
        )
    )
    conv.last_message_at = now
    if conv.status in ("resolved", "snoozed"):
        conv.status = "open"
        add_activity(db, conv, "Conversation reopened by a new customer message")

    assistant = get_assistant(db, workspace.id)
    if conv.handled_by == "human":
        # A human owns this conversation: flag it, don't auto-reply.
        if not conv.needs_human:
            conv.needs_human = True
        return None
    if assistant is None or assistant.status != "active" or not assistant.auto_reply_enabled:
        request_human(db, conv, "Automatic replies are turned off")
        return None

    plan = ReplyEngine(db, workspace, assistant).plan(content)
    text = get_provider().phrase(plan, assistant, content)

    reply_time = utcnow()
    reply = Message(
        workspace_id=workspace.id,
        conversation_id=conv.id,
        message_type="outgoing",
        sender_type="ai",
        content=text,
        meta={"intent": plan.intent, "product_ids": [str(i) for i in plan.product_ids], "facts": plan.facts},
        created_at=reply_time,
    )
    db.add(reply)
    conv.ai_intent = plan.intent
    conv.last_message_at = reply_time
    if conv.first_response_at is None:
        conv.first_response_at = reply_time

    for inq in plan.inquiries:
        db.add(
            ProductInquiry(
                workspace_id=workspace.id,
                conversation_id=conv.id,
                product_id=inq.product_id,
                query_text=inq.query_text[:2000],
                requested_color=inq.requested_color,
                requested_size=inq.requested_size,
                matched=inq.matched,
                in_stock=inq.in_stock,
            )
        )
    if plan.handover:
        request_human(db, conv, plan.handover_reason or "Assistant requested help")
    return reply


def agent_reply(db: Session, conv: Conversation, user: User, content: str, is_private: bool) -> Message:
    now = utcnow()
    msg = Message(
        workspace_id=conv.workspace_id,
        conversation_id=conv.id,
        message_type="outgoing",
        sender_type="agent",
        sender_user_id=user.id,
        content=content,
        is_private=is_private,
        created_at=now,
    )
    db.add(msg)
    if not is_private:
        if conv.handled_by != "human":
            add_activity(db, conv, f"{user.full_name} took over the conversation")
        conv.handled_by = "human"
        conv.needs_human = False
        conv.assignee_id = user.id
        conv.last_message_at = now
        if conv.first_response_at is None:
            conv.first_response_at = now
    return msg


def set_handler(db: Session, conv: Conversation, user: User, handled_by: str) -> None:
    if handled_by == conv.handled_by and not (handled_by == "human" and conv.needs_human):
        return
    if handled_by == "human":
        conv.handled_by = "human"
        conv.needs_human = False
        conv.assignee_id = user.id
        add_activity(db, conv, f"{user.full_name} took over the conversation")
    else:
        conv.handled_by = "ai"
        conv.needs_human = False
        conv.handover_reason = None
        conv.assignee_id = None
        add_activity(db, conv, f"{user.full_name} handed the conversation back to the AI assistant")


def set_assignee(db: Session, conv: Conversation, user: User, assignee_id: UUID | None) -> None:
    """Assign to a workspace member (validated) or unassign with None."""
    if assignee_id == conv.assignee_id:
        return
    if assignee_id is None:
        conv.assignee_id = None
        add_activity(db, conv, f"{user.full_name} unassigned the conversation")
        return
    member = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == conv.workspace_id, WorkspaceMember.user_id == assignee_id
        )
    )
    if member is None:
        raise ValueError("Assignee is not a member of this workspace")
    target = db.get(User, assignee_id)
    conv.assignee_id = assignee_id
    who = "themself" if assignee_id == user.id else target.full_name
    add_activity(db, conv, f"{user.full_name} assigned the conversation to {who}")
    if assignee_id != user.id:
        db.add(
            Notification(
                workspace_id=conv.workspace_id,
                type="assignment",
                title=f"{user.full_name} assigned you a conversation with {conv.contact.name}",
                body="",
                conversation_id=conv.id,
            )
        )


def set_status(db: Session, conv: Conversation, user: User, status: str) -> None:
    if status == conv.status:
        return
    conv.status = status
    if status == "resolved":
        conv.needs_human = False
    add_activity(db, conv, f"{user.full_name} marked the conversation as {status}")
