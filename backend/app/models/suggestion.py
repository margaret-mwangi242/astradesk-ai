import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._common import utcnow


class ProductSuggestion(Base):
    """A suggested improvement to a product's descriptive fields. Never applied without the owner's approval."""

    __tablename__ = "product_suggestions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # category | tags | description  (never price, stock, colours or sizes)
    field: Mapped[str] = mapped_column(String(20), nullable=False)
    # str for category/description, list[str] of tags to ADD for tags
    value: Mapped[dict] = mapped_column(JSON, nullable=False)  # {"value": ...}
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    # rules | customer_requests | llm
    source: Mapped[str] = mapped_column(String(30), nullable=False)
    # pending | accepted | dismissed
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    decided_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
