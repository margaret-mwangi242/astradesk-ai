"""Daily summaries.

`compute_summary` builds the numbers for one local calendar day (workspace
timezone). `store_missing_summaries` snapshots finished days (yesterday and up
to MAX_BACKFILL_DAYS back) and raises an in-app notification. Highlights are
plain sentences derived deterministically from the numbers - no LLM involved.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Conversation,
    DailySummary,
    Message,
    Notification,
    Product,
    ProductInquiry,
    Workspace,
)
from app.models._common import utcnow

log = logging.getLogger(__name__)

MAX_BACKFILL_DAYS = 7
# Don't snapshot "yesterday" until a few minutes after local midnight (late messages, clock skew).
GRACE = timedelta(minutes=5)


def workspace_tz(ws: Workspace) -> ZoneInfo:
    try:
        return ZoneInfo(ws.timezone or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def local_today(ws: Workspace, now: datetime | None = None) -> date:
    return (now or utcnow()).astimezone(workspace_tz(ws)).date()


def day_bounds(ws: Workspace, day: date) -> tuple[datetime, datetime]:
    tz = workspace_tz(ws)
    start = datetime.combine(day, time.min, tzinfo=tz)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def _count(db: Session, stmt) -> int:
    return db.scalar(stmt) or 0


def _core_numbers(db: Session, ws_id, start: datetime, end: datetime) -> dict:
    conv_ids = select(Conversation.id).where(
        Conversation.workspace_id == ws_id, Conversation.created_at >= start, Conversation.created_at < end
    )
    new_conversations = _count(db, select(func.count()).select_from(conv_ids.subquery()))

    msgs = dict(
        db.execute(
            select(Message.sender_type, func.count())
            .where(
                Message.workspace_id == ws_id,
                Message.created_at >= start,
                Message.created_at < end,
                Message.message_type != "activity",
                Message.is_private.is_(False),
            )
            .group_by(Message.sender_type)
        ).all()
    )

    handover_conv_ids = set(
        db.scalars(
            select(Notification.conversation_id).where(
                Notification.workspace_id == ws_id,
                Notification.type == "handover",
                Notification.created_at >= start,
                Notification.created_at < end,
            )
        ).all()
    )
    handovers = len(handover_conv_ids)

    # New conversations of the day that never needed a human (as of now).
    new_ids = set(db.scalars(conv_ids).all())
    ever_handed: set = set()
    if new_ids:
        ever_handed = set(
            db.scalars(
                select(Notification.conversation_id).where(
                    Notification.workspace_id == ws_id,
                    Notification.type == "handover",
                    Notification.conversation_id.in_(new_ids),
                )
            ).all()
        )
    ai_only = len(new_ids - ever_handed)

    pairs = db.execute(
        select(Conversation.created_at, Conversation.first_response_at).where(
            Conversation.workspace_id == ws_id,
            Conversation.created_at >= start,
            Conversation.created_at < end,
            Conversation.first_response_at.is_not(None),
        )
    ).all()
    avg_frt = round(sum((r - c).total_seconds() for c, r in pairs) / len(pairs), 1) if pairs else None

    return {
        "new_conversations": new_conversations,
        "customer_messages": msgs.get("contact", 0),
        "ai_replies": msgs.get("ai", 0),
        "team_replies": msgs.get("agent", 0),
        "handovers": handovers,
        "ai_only_conversations": ai_only,
        "ai_only_rate": round(ai_only / new_conversations, 3) if new_conversations else None,
        "avg_first_response_seconds": avg_frt,
    }


def compute_summary(db: Session, ws: Workspace, day: date, include_live_backlog: bool = True) -> dict:
    start, end = day_bounds(ws, day)
    core = _core_numbers(db, ws.id, start, end)
    prev_start, prev_end = day_bounds(ws, day - timedelta(days=1))
    prev_new = _count(
        db,
        select(func.count()).select_from(Conversation).where(
            Conversation.workspace_id == ws.id, Conversation.created_at >= prev_start, Conversation.created_at < prev_end
        ),
    )

    inq = (ProductInquiry.workspace_id == ws.id, ProductInquiry.created_at >= start, ProductInquiry.created_at < end)
    top = db.execute(
        select(Product.name, func.count(ProductInquiry.id))
        .join(ProductInquiry, ProductInquiry.product_id == Product.id)
        .where(*inq, Product.workspace_id == ws.id)
        .group_by(Product.name)
        .order_by(func.count(ProductInquiry.id).desc(), Product.name)
        .limit(5)
    ).all()
    oos = db.execute(
        select(Product.name, func.count(ProductInquiry.id))
        .join(ProductInquiry, ProductInquiry.product_id == Product.id)
        .where(*inq, Product.workspace_id == ws.id, ProductInquiry.in_stock.is_(False))
        .group_by(Product.name)
        .order_by(func.count(ProductInquiry.id).desc(), Product.name)
        .limit(5)
    ).all()
    unmatched = db.scalars(
        select(ProductInquiry.query_text)
        .where(*inq, ProductInquiry.matched.is_(False))
        .order_by(ProductInquiry.created_at.desc())
        .limit(5)
    ).all()

    data = {
        "day": day.isoformat(),
        "timezone": str(workspace_tz(ws)),
        **core,
        "previous_day_new_conversations": prev_new,
        "top_requested_products": [{"name": n, "count": c} for n, c in top],
        "out_of_stock_demand": [{"name": n, "count": c} for n, c in oos],
        "unmatched_requests": [t[:200] for t in unmatched],
    }
    if include_live_backlog:
        data["waiting_for_human_now"] = _count(
            db,
            select(func.count()).select_from(Conversation).where(
                Conversation.workspace_id == ws.id,
                Conversation.needs_human.is_(True),
                Conversation.status != "resolved",
            ),
        )
    data["highlights"] = highlights(data)
    return data


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def highlights(d: dict) -> list[str]:
    out: list[str] = []
    n = d["new_conversations"]
    if n == 0 and d["customer_messages"] == 0:
        return ["No customer messages this day."]
    prev = d.get("previous_day_new_conversations", 0)
    trend = ""
    if prev:
        change = round((n - prev) / prev * 100)
        trend = f" ({'+' if change >= 0 else ''}{change}% vs the day before)"
    out.append(f"{_plural(n, 'new conversation')}{trend}.")
    if d["ai_only_rate"] is not None and n:
        out.append(f"The AI assistant handled {d['ai_only_conversations']} of {n} on its own ({round(d['ai_only_rate'] * 100)}%).")
    if d["handovers"]:
        out.append(f"{_plural(d['handovers'], 'conversation')} needed a team member.")
    for item in d["out_of_stock_demand"][:3]:
        who = "customer asked" if item["count"] == 1 else "customers asked"
        out.append(f"{item['count']} {who} for {item['name']}, which is out of stock: consider restocking.")
    if d["unmatched_requests"]:
        out.append(
            f"{_plural(len(d['unmatched_requests']), 'request')} for things not in your catalogue, "
            f"e.g. \"{d['unmatched_requests'][0][:80]}\"."
        )
    if d.get("waiting_for_human_now"):
        out.append(f"{_plural(d['waiting_for_human_now'], 'conversation')} still waiting for a human reply.")
    return out


def store_missing_summaries(db: Session, ws: Workspace, now: datetime | None = None) -> list[date]:
    """Snapshot finished days that don't have a summary yet. Returns days created."""
    now = now or utcnow()
    tz = workspace_tz(ws)
    local_now = now.astimezone(tz)
    last_finished = local_now.date() - timedelta(days=1)
    if local_now - datetime.combine(local_now.date(), time.min, tzinfo=tz) < GRACE:
        last_finished -= timedelta(days=1)
    first_day = max(last_finished - timedelta(days=MAX_BACKFILL_DAYS - 1), ws.created_at.astimezone(tz).date())
    existing = set(
        db.scalars(
            select(DailySummary.day).where(DailySummary.workspace_id == ws.id, DailySummary.day >= first_day)
        ).all()
    )
    created: list[date] = []
    latest_data: dict = {}
    day = first_day
    while day <= last_finished:
        if day not in existing:
            latest_data = compute_summary(db, ws, day, include_live_backlog=(day == last_finished))
            db.add(DailySummary(workspace_id=ws.id, day=day, data=latest_data, generated_at=now))
            created.append(day)
        day += timedelta(days=1)
    if created:
        db.add(
            Notification(
                workspace_id=ws.id,
                type="daily_summary",
                title=f"Daily summary for {created[-1].strftime('%a %d %b')} is ready",
                body=" ".join(latest_data.get("highlights", [])[:2]),
            )
        )
        try:
            db.commit()
        except IntegrityError:
            db.rollback()  # another worker stored it first
            return []
    return created


def run_once(session_factory, now: datetime | None = None) -> int:
    """Snapshot summaries for every workspace. Returns number of summaries created."""
    total = 0
    with session_factory() as db:
        ids = db.scalars(select(Workspace.id)).all()
    for ws_id in ids:
        try:
            with session_factory() as db:
                ws = db.get(Workspace, ws_id)
                if ws is not None:
                    total += len(store_missing_summaries(db, ws, now))
        except Exception:  # one bad workspace must not stop the others
            log.exception("daily summary failed for workspace %s", ws_id)
    return total
