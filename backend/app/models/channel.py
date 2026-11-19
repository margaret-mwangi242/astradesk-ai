import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._common import utcnow

CHANNEL_TYPES = ("test", "website", "instagram", "facebook", "whatsapp", "tiktok", "email")


class Channel(Base):
    """A connected messaging channel (an "inbox" in Chatwoot terms)."""

    __tablename__ = "channels"
    __table_args__ = (UniqueConstraint("type", "external_id", name="uq_channel_type_external_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    type: Mapped[str] = mapped_column(String(30), nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    # connected | disconnected | pending_approval
    status: Mapped[str] = mapped_column(String(30), default="connected")
    # True when this channel is simulated because official API access is not available.
    is_mock: Mapped[bool] = mapped_column(Boolean, default=True)
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    # Public identifier for embeddable channels (website widget). Not a secret, but rotatable.
    # Provider-side id, e.g. the WhatsApp phone-number ID. Unique per channel type.
    external_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    public_token: Mapped[str | None] = mapped_column(String(64), unique=True, index=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
