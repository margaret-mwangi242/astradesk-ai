from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Tone = Literal["friendly", "professional", "playful", "concise"]


class AssistantUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    purpose: str | None = Field(default=None, max_length=2000)
    instructions: str | None = Field(default=None, max_length=5000)
    status: Literal["draft", "active", "paused"] | None = None
    tone: Tone | None = None
    greeting_message: str | None = Field(default=None, max_length=1000)
    fallback_message: str | None = Field(default=None, max_length=1000)
    business_policies: str | None = Field(default=None, max_length=5000)
    auto_reply_enabled: bool | None = None
    handover_keywords: list[str] | None = Field(default=None, max_length=50)


class AssistantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workspace_id: UUID
    name: str
    purpose: str
    instructions: str
    status: str
    tone: str
    greeting_message: str
    fallback_message: str
    business_policies: str
    auto_reply_enabled: bool
    handover_keywords: list[str]
    created_at: datetime
    updated_at: datetime | None
