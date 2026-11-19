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
MAX_BACKFILL_WEEKS = 4
PERIOD_DAYS = {"day": 1, "week": 7}
# Don't snapshot "yesterday" until a few minutes after local midnight (late messages, clock skew).
GRACE = timedelta(minutes=5)


def workspace_tz(ws: Workspace) -> ZoneInfo:
    try:
        return ZoneInfo(ws.timezone or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def local_today(ws: Workspace, now: datetime | None = None) -> date:
    return (now or utcnow()).astimezone(workspace_tz(ws)).date()


def period_bounds(ws: Workspace, first_day: date, days: int) -> tuple[datetime, datetime]:
    """UTC bounds of `days` local calendar days starting at `first_day` (DST-safe: built from local midnights)."""
    tz = workspace_tz(ws)
    start = datetime.combine(first_day, time.min, tzinfo=tz)
    end = datetime.combine(first_day + timedelta(days=days), time.min, tzinfo=tz)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def day_bounds(ws: Workspace, day: date) -> tuple[datetime, datetime]:
    return period_bounds(ws, day, 1)


def week_start(day: date) -> date:
    """Monday of the week containing `day`."""
    return day - timedelta(days=day.weekday())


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


def _new_conversations(db: Session, ws_id, start: datetime, end: datetime) -> int:
    return _count(
        db,
        select(func.count()).select_from(Conversation).where(
            Conversation.workspace_id == ws_id, Conversation.created_at >= start, Conversation.created_at < end
        ),
    )


def compute_period(
    db: Session, ws: Workspace, first_day: date, period: str = "day", include_live_backlog: bool = True
) -> dict:
    """Numbers + highlights for one day or one week (Monday-Sunday) in the workspace timezone."""
    days = PERIOD_DAYS[period]
    start, end = period_bounds(ws, first_day, days)
    core = _core_numbers(db, ws.id, start, end)
    prev_start, prev_end = period_bounds(ws, first_day - timedelta(days=days), days)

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
        "period": period,
        "day": first_day.isoformat(),  # first day of the period
        "end_day": (first_day + timedelta(days=days - 1)).isoformat(),
        "timezone": str(workspace_tz(ws)),
        **core,
        "previous_period_new_conversations": _new_conversations(db, ws.id, prev_start, prev_end),
        "top_requested_products": [{"name": n, "count": c} for n, c in top],
        "out_of_stock_demand": [{"name": n, "count": c} for n, c in oos],
        "unmatched_requests": [t[:200] for t in unmatched],
    }
    if period == "week":
        breakdown = []
        for i in range(days):
            d = first_day + timedelta(days=i)
            ds, de = day_bounds(ws, d)
            breakdown.append({"day": d.isoformat(), "new_conversations": _new_conversations(db, ws.id, ds, de)})
        data["daily_breakdown"] = breakdown
        busiest = max(breakdown, key=lambda x: x["new_conversations"])
        data["busiest_day"] = busiest["day"] if busiest["new_conversations"] else None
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


def compute_summary(db: Session, ws: Workspace, day: date, include_live_backlog: bool = True) -> dict:
    return compute_period(db, ws, day, "day", include_live_backlog)


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def highlights(d: dict) -> list[str]:
    weekly = d.get("period") == "week"
    out: list[str] = []
    n = d["new_conversations"]
    if n == 0 and d["customer_messages"] == 0:
        return [f"No customer messages this {'week' if weekly else 'day'}."]
    prev = d.get("previous_period_new_conversations", 0)
    trend = ""
    if prev:
        change = round((n - prev) / prev * 100)
        trend = f" ({'+' if change >= 0 else ''}{change}% vs the {'previous week' if weekly else 'day before'})"
    out.append(f"{_plural(n, 'new conversation')}{trend}.")
    if weekly and d.get("busiest_day"):
        busiest = date.fromisoformat(d["busiest_day"])
        top = max(x["new_conversations"] for x in d["daily_breakdown"])
        out.append(f"Busiest day: {busiest.strftime('%A')} ({_plural(top, 'conversation')}).")
    if d["ai_only_rate"] is not None and n:
        out.append(f"The AI assistant handled {d['ai_only_conversations']} of {n} on its own ({round(d['ai_only_rate'] * 100)}%).")
    if d["handovers"]:
        out.append(f"{_plural(d['handovers'], 'conversation')} needed a team member.")
    if weekly and d["top_requested_products"]:
        t = d["top_requested_products"][0]
        out.append(f"Most asked-about product: {t['name']} ({_plural(t['count'], 'request')}).")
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


def _last_finished_start(ws: Workspace, now: datetime, period: str) -> date:
    """First day of the most recent period that ended at least GRACE ago."""
    tz = workspace_tz(ws)
    local_now = now.astimezone(tz)
    current_start = local_now.date() if period == "day" else week_start(local_now.date())
    step = timedelta(days=PERIOD_DAYS[period])
    last = current_start - step
    started = datetime.combine(current_start, time.min, tzinfo=tz)
    if local_now - started < GRACE:
        last -= step
    return last


def store_missing_periods(db: Session, ws: Workspace, period: str, now: datetime | None = None) -> list[date]:
    """Snapshot finished periods without a stored summary (with backfill). Caller commits."""
    now = now or utcnow()
    tz = workspace_tz(ws)
    step = timedelta(days=PERIOD_DAYS[period])
    backfill = MAX_BACKFILL_DAYS if period == "day" else MAX_BACKFILL_WEEKS
    last = _last_finished_start(ws, now, period)
    created_day = ws.created_at.astimezone(tz).date()
    earliest = created_day if period == "day" else week_start(created_day)
    first = max(last - step * (backfill - 1), earliest)
    existing = set(
        db.scalars(
            select(DailySummary.day).where(
                DailySummary.workspace_id == ws.id, DailySummary.period == period, DailySummary.day >= first
            )
        ).all()
    )
    created: list[date] = []
    latest: dict = {}
    d = first
    while d <= last:
        if d not in existing:
            latest = compute_period(db, ws, d, period, include_live_backlog=(d == last))
            db.add(DailySummary(workspace_id=ws.id, period=period, day=d, data=latest, generated_at=now))
            created.append(d)
        d += step
    if created:
        c = created[-1]
        if period == "day":
            title = f"Daily summary for {c.strftime('%a %d %b')} is ready"
        else:
            title = f"Weekly report for {c.strftime('%d %b')} - {(c + timedelta(days=6)).strftime('%d %b')} is ready"
        db.add(
            Notification(
                workspace_id=ws.id,
                type="daily_summary" if period == "day" else "weekly_report",
                title=title,
                body=" ".join(latest.get("highlights", [])[:2]),
            )
        )
    return created


def store_missing_summaries(db: Session, ws: Workspace, now: datetime | None = None) -> dict[str, list[date]]:
    """Daily and weekly snapshots in one transaction, honouring the workspace's report settings.

    Returns the period starts created, by period. A disabled period is skipped entirely; if it is
    re-enabled later, the normal backfill window applies.
    """
    created = {
        "day": store_missing_periods(db, ws, "day", now) if ws.daily_summary_enabled else [],
        "week": store_missing_periods(db, ws, "week", now) if ws.weekly_report_enabled else [],
    }
    if created["day"] or created["week"]:
        try:
            db.commit()
        except IntegrityError:
            db.rollback()  # another process stored them first
            return {"day": [], "week": []}
    return created


def run_once(session_factory, now: datetime | None = None) -> int:
    """Snapshot summaries for every workspace. Returns number of snapshots (daily + weekly) created."""
    total = 0
    with session_factory() as db:
        ids = db.scalars(select(Workspace.id)).all()
    for ws_id in ids:
        try:
            with session_factory() as db:
                ws = db.get(Workspace, ws_id)
                if ws is not None:
                    total += sum(len(v) for v in store_missing_summaries(db, ws, now).values())
        except Exception:  # one bad workspace must not stop the others
            log.exception("summary snapshot failed for workspace %s", ws_id)
    return total
