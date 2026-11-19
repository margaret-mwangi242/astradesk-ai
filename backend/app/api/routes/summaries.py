from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from app.api.deps import DbSession, WorkspaceCtx
from app.models import DailySummary
from app.services.summaries import compute_period, local_today, week_start

router = APIRouter(prefix="/workspaces/{workspace_id}/summaries", tags=["summaries"])


def _stored(row: DailySummary) -> dict:
    return {**row.data, "period": row.period, "day": row.day.isoformat(), "generated_at": row.generated_at.isoformat(), "snapshot": True}


def _get(ctx, db, period: str, first_day: date, current_start: date) -> dict:
    if first_day < current_start:
        row = db.scalar(
            select(DailySummary).where(
                DailySummary.workspace_id == ctx.id, DailySummary.period == period, DailySummary.day == first_day
            )
        )
        if row is not None:
            return _stored(row)
    data = compute_period(db, ctx.workspace, first_day, period)
    return {**data, "snapshot": False, "partial": first_day == current_start}


def _parse_day(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(422, "Use YYYY-MM-DD") from exc


@router.get("")
def list_summaries(
    ctx: WorkspaceCtx,
    db: DbSession,
    period: Literal["day", "week"] = "day",
    limit: int = Query(default=14, ge=1, le=90),
):
    rows = db.scalars(
        select(DailySummary)
        .where(DailySummary.workspace_id == ctx.id, DailySummary.period == period)
        .order_by(DailySummary.day.desc())
        .limit(limit)
    ).all()
    return [_stored(r) for r in rows]


@router.get("/week/{start}")
def get_week(start: str, ctx: WorkspaceCtx, db: DbSession):
    """`start` is the Monday (YYYY-MM-DD) of the week, or "current"."""
    current = week_start(local_today(ctx.workspace))
    first = current if start == "current" else _parse_day(start)
    if first.weekday() != 0:
        raise HTTPException(422, "Weeks start on Monday")
    if first > current or first < current - timedelta(weeks=53):
        raise HTTPException(422, "week is out of range")
    return _get(ctx, db, "week", first, current)


@router.get("/{day}")
def get_summary(day: str, ctx: WorkspaceCtx, db: DbSession):
    """`day` is YYYY-MM-DD or "today". Past days return the stored snapshot when available."""
    today = local_today(ctx.workspace)
    target = today if day == "today" else _parse_day(day)
    if target > today or target < today - timedelta(days=366):
        raise HTTPException(422, "day is out of range")
    return _get(ctx, db, "day", target, today)
