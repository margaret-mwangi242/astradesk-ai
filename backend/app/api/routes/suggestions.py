"""Catalogue suggestions (category, tags, description drafts) - always owner-approved."""

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.deps import DbSession, WorkspaceCtx
from app.models import Product, ProductSuggestion
from app.models._common import utcnow
from app.services import product_suggestions as ps
from app.services.ai.providers import get_description_rewriter

# Registered BEFORE the products router so /products/suggestions isn't captured by /products/{product_id}.
router = APIRouter(prefix="/workspaces/{workspace_id}/products/suggestions", tags=["suggestions"])


class SuggestionOut(BaseModel):
    id: UUID
    product_id: UUID
    product_name: str
    field: str
    current: Any
    value: Any
    reason: str
    source: str
    status: str


class AcceptIn(BaseModel):
    # Optional owner edit: str for category/description, list[str] for tags.
    value: str | list[str] | None = None


def _out(s: ProductSuggestion, p: Product) -> SuggestionOut:
    current = {"category": p.category, "description": p.description, "tags": p.tags}[s.field]
    return SuggestionOut(id=s.id, product_id=p.id, product_name=p.name, field=s.field, current=current,
                         value=s.value.get("value"), reason=s.reason, source=s.source, status=s.status)


@router.post("/generate")
def generate(ctx: WorkspaceCtx, db: DbSession):
    created = ps.generate(db, ctx.id, rewrite=get_description_rewriter())
    db.commit()
    return {"created": created, "total": sum(created.values())}


@router.get("", response_model=list[SuggestionOut])
def list_suggestions(
    ctx: WorkspaceCtx,
    db: DbSession,
    status_filter: Literal["pending", "accepted", "dismissed"] = Query(default="pending", alias="status"),
):
    rows = db.execute(
        select(ProductSuggestion, Product)
        .join(Product, Product.id == ProductSuggestion.product_id)
        .where(ProductSuggestion.workspace_id == ctx.id, ProductSuggestion.status == status_filter, Product.workspace_id == ctx.id)
        .order_by(Product.name, ProductSuggestion.field, ProductSuggestion.created_at)
    ).all()
    return [_out(s, p) for s, p in rows]


def _load(db, ctx, sid: UUID) -> tuple[ProductSuggestion, Product]:
    s = db.scalar(select(ProductSuggestion).where(ProductSuggestion.id == sid, ProductSuggestion.workspace_id == ctx.id))
    if s is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Suggestion not found")
    if s.status != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Suggestion was already {s.status}")
    p = db.scalar(select(Product).options(selectinload(Product.variants)).where(Product.id == s.product_id, Product.workspace_id == ctx.id))
    return s, p


@router.post("/{suggestion_id}/accept", response_model=SuggestionOut)
def accept(suggestion_id: UUID, payload: AcceptIn, ctx: WorkspaceCtx, db: DbSession):
    s, p = _load(db, ctx, suggestion_id)
    edited = payload.value
    if edited is not None:
        if s.field == "tags" and not isinstance(edited, list):
            raise HTTPException(422, "Tags must be a list")
        if s.field != "tags" and (not isinstance(edited, str) or not edited.strip()):
            raise HTTPException(422, "Value must be non-empty text")
    try:
        ps.apply(p, s, edited)
    except ps.SuggestionConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    if edited is not None:
        s.value = {"value": edited, "original": s.value.get("value")}
    s.status, s.decided_by_id, s.decided_at = "accepted", ctx.user.id, utcnow()
    db.commit()
    return _out(s, p)


@router.post("/{suggestion_id}/dismiss", response_model=SuggestionOut)
def dismiss(suggestion_id: UUID, ctx: WorkspaceCtx, db: DbSession):
    s, p = _load(db, ctx, suggestion_id)
    s.status, s.decided_by_id, s.decided_at = "dismissed", ctx.user.id, utcnow()
    db.commit()
    return _out(s, p)
