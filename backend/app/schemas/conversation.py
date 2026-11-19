import re
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

ChannelType = Literal["test", "website", "instagram", "facebook", "whatsapp", "tiktok", "email"]


class ChannelCreate(BaseModel):
    type: ChannelType
    name: str = Field(min_length=1, max_length=150)
    # WhatsApp (real connection): the Cloud API phone-number ID from Meta's API Setup page.
    phone_number_id: str | None = Field(default=None, pattern=r"^\d{5,30}$")
    # WhatsApp Business Account ID (needed to sync message templates).
    business_account_id: str | None = Field(default=None, pattern=r"^\d{5,30}$")


class ChannelUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    status: Literal["connected", "disconnected"] | None = None
    # Website widget only: sites allowed to embed the chat. Empty list = any site.
    allowed_origins: list[str] | None = Field(default=None, max_length=20)
    business_account_id: str | None = Field(default=None, pattern=r"^\d{5,30}$")

    @field_validator("allowed_origins")
    @classmethod
    def check_origins(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return v
        out = []
        for o in v:
            o = o.strip().rstrip("/")
            if not re.fullmatch(r"https?://[A-Za-z0-9.\-]+(:\d{1,5})?", o):
                raise ValueError(f"invalid origin {o!r}; use e.g. https://shop.example.com")
            out.append(o.lower())
        return out


class ChannelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    type: str
    name: str
    status: str
    is_mock: bool
    created_at: datetime
    external_id: str | None = None
    public_token: str | None = None
    allowed_origins: list[str] = []
    display_phone_number: str | None = None
    business_account_id: str | None = None
    embed_snippet: str | None = None
    demo_url: str | None = None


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
    delivery_status: str | None = None
    delivery_error: str | None = None
    created_at: datetime


class AssigneeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    full_name: str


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
    assignee: AssigneeOut | None = None
    ai_intent: str | None
    last_message_at: datetime
    created_at: datetime
    last_message_preview: str | None = None


class ReplyWindow(BaseModel):
    applies: bool  # only real WhatsApp conversations have a 24 h service window
    open: bool
    expires_at: datetime | None


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]
    reply_window: ReplyWindow | None = None


class AgentReply(BaseModel):
    content: str = Field(min_length=1, max_length=5000)
    is_private: bool = False


class ConversationUpdate(BaseModel):
    status: Literal["open", "pending", "resolved", "snoozed"] | None = None
    handled_by: Literal["ai", "human"] | None = None
    # Send null explicitly to unassign; omit to leave unchanged.
    assignee_id: UUID | None = None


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


class TemplateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    channel_id: UUID
    name: str
    language: str
    category: str
    status: str
    parameter_format: str
    header_text: str | None
    body_text: str
    footer_text: str | None
    parameters: list[dict]
    supported: bool
    unsupported_reason: str | None
    synced_at: datetime
    sendable: bool = False
    not_sendable_reason: str | None = None


class TemplateSend(BaseModel):
    template_id: UUID
    parameters: dict[str, str] = Field(default_factory=dict, max_length=50)


class WhatsAppStart(TemplateSend):
    phone: str = Field(pattern=r"^\+[1-9]\d{7,14}$", description="E.164, e.g. +254712345678")
    contact_name: str = Field(default="", max_length=150)
    opt_in_confirmed: bool = Field(description="The customer agreed to receive WhatsApp messages from this business")
