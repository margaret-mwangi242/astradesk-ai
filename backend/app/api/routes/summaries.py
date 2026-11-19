from datetime import date, timedelta

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from app.api.deps import DbSession, WorkspaceCtx
from app.models import DailySummary
from app.services.summaries import compute_summary, local_today

router = APIRouter(prefix="/workspaces/{workspace_id}/summaries", tags=["summaries"])


@router.get("")
def list_summaries(ctx: WorkspaceCtx, db: DbSession, limit: int = Query(default=14, ge=1, le=90)):
    rows = db.scalars(
        select(DailySummary)
        .where(DailySummary.workspace_id == ctx.id)
        .order_by(DailySummary.day.desc())
        .limit(limit)
    ).all()
    return [{"day": r.day.isoformat(), "generated_at": r.generated_at.isoformat(), "snapshot": True, **r.data} for r in rows]


@router.get("/{day}")
def get_summary(day: str, ctx: WorkspaceCtx, db: DbSession):
    """`day` is YYYY-MM-DD or "today". Past days return the stored snapshot when available."""
    today = local_today(ctx.workspace)
    if day == "today":
        target = today
    else:
        try:
            target = date.fromisoformat(day)
        except ValueError as exc:
            raise HTTPException(422, "day must be YYYY-MM-DD or 'today'") from exc
    if target > today or target < today - timedelta(days=366):
        raise HTTPException(422, "day is out of range")
    if target < today:
        row = db.scalar(select(DailySummary).where(DailySummary.workspace_id == ctx.id, DailySummary.day == target))
        if row is not None:
            return {"day": row.day.isoformat(), "generated_at": row.generated_at.isoformat(), "snapshot": True, **row.data}
    data = compute_summary(db, ctx.workspace, target)
    return {**data, "snapshot": False, "partial": target == today}
