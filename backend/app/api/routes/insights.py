from datetime import timedelta
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import func, select

from app.api.deps import DbSession, WorkspaceCtx
from app.models import Conversation, Message, Notification, Product, ProductInquiry
from app.models._common import utcnow

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["insights"])


@router.get("/insights")
def insights(ctx: WorkspaceCtx, db: DbSession, days: int = Query(default=30, ge=1, le=365)):
    since = utcnow() - timedelta(days=days)
    ws = ctx.id

    conv_where = (Conversation.workspace_id == ws, Conversation.created_at >= since)
    total = db.scalar(select(func.count()).select_from(Conversation).where(*conv_where)) or 0
    resolved = db.scalar(
        select(func.count()).select_from(Conversation).where(*conv_where, Conversation.status == "resolved")
    ) or 0
    needs_human = db.scalar(
        select(func.count())
        .select_from(Conversation)
        .where(Conversation.workspace_id == ws, Conversation.needs_human.is_(True), Conversation.status != "resolved")
    ) or 0
    ai_handled = db.scalar(
        select(func.count()).select_from(Conversation).where(*conv_where, Conversation.handled_by == "ai")
    ) or 0

    msg_counts = dict(
        db.execute(
            select(Message.sender_type, func.count())
            .where(Message.workspace_id == ws, Message.created_at >= since)
            .group_by(Message.sender_type)
        ).all()
    )

    # Average first response time in seconds (Python-side for DB portability).
    pairs = db.execute(
        select(Conversation.created_at, Conversation.first_response_at).where(
            *conv_where, Conversation.first_response_at.is_not(None)
        )
    ).all()
    avg_first_response = (
        round(sum((r - c).total_seconds() for c, r in pairs) / len(pairs), 2) if pairs else None
    )

    inq_where = (ProductInquiry.workspace_id == ws, ProductInquiry.created_at >= since)
    top_products = db.execute(
        select(Product.id, Product.name, func.count(ProductInquiry.id).label("n"))
        .join(ProductInquiry, ProductInquiry.product_id == Product.id)
        .where(*inq_where, Product.workspace_id == ws)
        .group_by(Product.id, Product.name)
        .order_by(func.count(ProductInquiry.id).desc())
        .limit(10)
    ).all()
    out_of_stock = db.execute(
        select(Product.id, Product.name, func.count(ProductInquiry.id).label("n"))
        .join(ProductInquiry, ProductInquiry.product_id == Product.id)
        .where(*inq_where, Product.workspace_id == ws, ProductInquiry.in_stock.is_(False))
        .group_by(Product.id, Product.name)
        .order_by(func.count(ProductInquiry.id).desc())
        .limit(10)
    ).all()
    unmatched = db.execute(
        select(ProductInquiry.query_text, ProductInquiry.created_at)
        .where(*inq_where, ProductInquiry.matched.is_(False))
        .order_by(ProductInquiry.created_at.desc())
        .limit(10)
    ).all()
    intents = db.execute(
        select(Conversation.ai_intent, func.count())
        .where(*conv_where, Conversation.ai_intent.is_not(None))
        .group_by(Conversation.ai_intent)
        .order_by(func.count().desc())
    ).all()

    return {
        "period_days": days,
        "conversations": {
            "total": total,
            "resolved": resolved,
            "needs_human": needs_human,
            "handled_by_ai": ai_handled,
        },
        "messages": {
            "from_customers": msg_counts.get("contact", 0),
            "ai_replies": msg_counts.get("ai", 0),
            "agent_replies": msg_counts.get("agent", 0),
        },
        "avg_first_response_seconds": avg_first_response,
        "top_requested_products": [{"product_id": str(i), "name": n, "count": c} for i, n, c in top_products],
        "out_of_stock_demand": [{"product_id": str(i), "name": n, "count": c} for i, n, c in out_of_stock],
        "unmatched_requests": [{"text": t, "at": at.isoformat()} for t, at in unmatched],
        "intents": [{"intent": i, "count": c} for i, c in intents],
    }


@router.get("/notifications")
def list_notifications(ctx: WorkspaceCtx, db: DbSession, unread_only: bool = False):
    stmt = select(Notification).where(Notification.workspace_id == ctx.id)
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    rows = db.scalars(stmt.order_by(Notification.created_at.desc()).limit(100)).all()
    return [
        {
            "id": str(n.id),
            "type": n.type,
            "title": n.title,
            "body": n.body,
            "conversation_id": str(n.conversation_id) if n.conversation_id else None,
            "read": n.read_at is not None,
            "created_at": n.created_at.isoformat(),
        }
        for n in rows
    ]


@router.post("/notifications/{notification_id}/read", status_code=status.HTTP_204_NO_CONTENT)
def mark_read(notification_id: UUID, ctx: WorkspaceCtx, db: DbSession):
    n = db.scalar(select(Notification).where(Notification.id == notification_id, Notification.workspace_id == ctx.id))
    if n is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notification not found")
    if n.read_at is None:
        n.read_at = utcnow()
        db.commit()
