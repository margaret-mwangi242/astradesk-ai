import uuid
from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._common import utcnow


class DailySummary(Base):
    """Immutable snapshot of one local period (a day, or a Monday-Sunday week) for a workspace.

    The table keeps its original name; `period` distinguishes daily summaries from weekly reports
    and `day` is the first local day of the period.
    """

    __tablename__ = "daily_summaries"
    __table_args__ = (UniqueConstraint("workspace_id", "period", "day", name="uq_summary_workspace_period_day"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # day | week
    period: Mapped[str] = mapped_column(String(10), nullable=False, default="day", server_default="day")
    day: Mapped[date] = mapped_column(Date, nullable=False)
    data: Mapped[dict] = mapped_column(JSON, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
