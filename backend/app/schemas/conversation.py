from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

ChannelType = Literal["test", "website", "instagram", "facebook", "whatsapp", "tiktok", "email"]


class ChannelCreate(BaseModel):
    type: ChannelType
    name: str = Field(min_length=1, max_length=150)


class ChannelUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    status: Literal["connected", "disconnected"] | None = None


class ChannelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    type: str
    name: str
    status: str
    is_mock: bool
    created_at: datetime


class ContactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    email: str | None
    phone: str | None
    external_id: str | None


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    conversation_id: UUID
    message_type: str
    sender_type: str
    sender_user_id: UUID | None
    content: str
    is_private: bool
    meta: dict
    created_at: datetime


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    channel: ChannelOut
    contact: ContactOut
    status: str
    handled_by: str
    needs_human: bool
    handover_reason: str | None
    assignee_id: UUID | None
    ai_intent: str | None
    last_message_at: datetime
    created_at: datetime
    last_message_preview: str | None = None


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


class AgentReply(BaseModel):
    content: str = Field(min_length=1, max_length=5000)
    is_private: bool = False


class ConversationUpdate(BaseModel):
    status: Literal["open", "pending", "resolved", "snoozed"] | None = None
    handled_by: Literal["ai", "human"] | None = None


class SimulateStart(BaseModel):
    """Start (or continue) a test conversation as a fictional customer."""

    channel_id: UUID | None = None
    contact_name: str = Field(default="Test Customer", min_length=1, max_length=150)
    content: str = Field(min_length=1, max_length=5000)


class SimulateMessage(BaseModel):
    content: str = Field(min_length=1, max_length=5000)


class SimulateResult(BaseModel):
    conversation: ConversationDetail
    ai_reply: MessageOut | None
