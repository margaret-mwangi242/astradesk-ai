import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._common import utcnow

DEFAULT_HANDOVER_KEYWORDS = [
    "human",
    "agent",
    "person",
    "manager",
    "complaint",
    "refund",
    "speak to someone",
]


class Assistant(Base):
    """The AI assistant configuration for a workspace (one active per workspace)."""

    __tablename__ = "assistants"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    instructions: Mapped[str] = mapped_column(Text, nullable=False)
    # draft | active | paused
    status: Mapped[str] = mapped_column(String(30), default="draft")

    tone: Mapped[str] = mapped_column(String(30), default="friendly", server_default="friendly")
    greeting_message: Mapped[str] = mapped_column(
        Text, default="Hi! How can I help you today?", server_default="Hi! How can I help you today?"
    )
    fallback_message: Mapped[str] = mapped_column(
        Text,
        default="Let me connect you with a team member who can help with that.",
        server_default="Let me connect you with a team member who can help with that.",
    )
    business_policies: Mapped[str] = mapped_column(Text, default="", server_default="")
    auto_reply_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    handover_keywords: Mapped[list] = mapped_column(
        JSON, default=lambda: list(DEFAULT_HANDOVER_KEYWORDS)
    )

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
