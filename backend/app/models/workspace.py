
import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Workspace(Base):
    __tablename__ = "workspaces"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )

    name: Mapped[str] = mapped_column(
        String(200),
        nullable=False
    )

    country: Mapped[str] = mapped_column(
        String(2),
        nullable=False
    )

    timezone: Mapped[str] = mapped_column(
        String(100),
        default="UTC"
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        default="USD"
    )

    description: Mapped[str] = mapped_column(
        Text,
        default="",
        server_default=""
    )

    # Automatic report snapshots + alerts (live "so far" views are always available).
    daily_summary_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    weekly_report_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc)
    )
