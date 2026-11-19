from decimal import Decimal
from uuid import UUID

from typing import Literal

from fastapi import APIRouter, File, HTTPException, Query, UploadFile, status
from sqlalchemy import or_, select
from sqlalchemy.orm import selectinload

from app.api.deps import DbSession, WorkspaceCtx, get_scoped
from app.models import Product, ProductVariant
from app.schemas.product import ProductCreate, ProductOut, ProductUpdate, VariantIn
from app.services import csv_import
from app.services.catalogue import missing_fields, total_stock

router = APIRouter(prefix="/workspaces/{workspace_id}/products", tags=["products"])


def to_out(p: Product) -> ProductOut:
    out = ProductOut.model_validate(p)
    out.missing_fields = missing_fields(p)
    out.total_stock = total_stock(p)
    return out


def _load(db, workspace_id: UUID, product_id: UUID) -> Product:
    p = db.scalar(
        select(Product)
        .options(selectinload(Product.variants))
        .where(Product.id == product_id, Product.workspace_id == workspace_id)
    )
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found")
    return p


def _set_variants(product: Product, variants: list[VariantIn], workspace_id: UUID) -> None:
    existing = {v.id: v for v in product.variants}
    new_list = []
    for v in variants:
        data = v.model_dump(exclude={"id"})
        if v.id is not None and v.id in existing:
            obj = existing[v.id]
            for k, val in data.items():
                setattr(obj, k, val)
        else:
            obj = ProductVariant(workspace_id=workspace_id, **data)
        new_list.append(obj)
    product.variants = new_list


@router.get("", response_model=list[ProductOut])
def list_products(
    ctx: WorkspaceCtx,
    db: DbSession,
    status_filter: str | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None, max_length=200),
):
    stmt = (
        select(Product)
        .options(selectinload(Product.variants))
        .where(Product.workspace_id == ctx.id)
        .order_by(Product.created_at.desc())
    )
    if status_filter:
        stmt = stmt.where(Product.status == status_filter)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Product.name.ilike(like), Product.category.ilike(like), Product.description.ilike(like)))
    return [to_out(p) for p in db.scalars(stmt).all()]


@router.post("", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
def create_product(payload: ProductCreate, ctx: WorkspaceCtx, db: DbSession):
    data = payload.model_dump(exclude={"variants", "currency"})
    product = Product(
        workspace_id=ctx.id,
        currency=(payload.currency or ctx.workspace.currency).upper(),
        source="manual",
        **data,
    )
    product.variants = []
    _set_variants(product, payload.variants, ctx.id)
    db.add(product)
    db.commit()
    return to_out(_load(db, ctx.id, product.id))


@router.post("/import")
async def import_csv(
    ctx: WorkspaceCtx,
    db: DbSession,
    file: UploadFile = File(...),
    dry_run: bool = Query(default=True),
    on_duplicate: Literal["skip", "update"] = Query(default="skip"),
):
    """Import products from CSV (one row per variant). dry_run=true only previews.

    New products are created as drafts for review; existing names are skipped or updated.
    """
    raw = await file.read(csv_import.MAX_BYTES + 1)
    try:
        parsed = csv_import.parse_csv(raw)
    except csv_import.CsvImportError as exc:
        raise HTTPException(422, str(exc)) from exc
    plan = csv_import.plan_import(db, ctx.id, parsed, on_duplicate)
    if not dry_run:
        csv_import.apply_import(db, ctx.id, ctx.workspace.currency, plan)
        db.commit()
    counts = {a: sum(1 for i in plan if i.action == a) for a in ("create", "update", "skip")}
    return {
        "dry_run": dry_run,
        "counts": counts,
        "items": [
            {
                "action": i.action,
                "name": i.product.name,
                "price": str(i.product.price),
                "category": i.product.category,
                "variants": len(i.product.variants),
                "total_stock": sum(v.stock_quantity for v in i.product.variants),
                "rows": i.product.rows,
            }
            for i in plan
        ],
        "errors": [{"row": e.row, "message": e.message} for e in parsed.errors],
        "warnings": [{"row": w.row, "message": w.message} for w in parsed.warnings],
        "columns": parsed.columns,
        "ignored_columns": parsed.ignored_columns,
    }


@router.get("/{product_id}", response_model=ProductOut)
def get_product(product_id: UUID, ctx: WorkspaceCtx, db: DbSession):
    return to_out(_load(db, ctx.id, product_id))


@router.patch("/{product_id}", response_model=ProductOut)
def update_product(product_id: UUID, payload: ProductUpdate, ctx: WorkspaceCtx, db: DbSession):
    product = _load(db, ctx.id, product_id)
    data = payload.model_dump(exclude_unset=True, exclude={"variants"})
    for k, v in data.items():
        if v is not None:
            setattr(product, k, v)
    if payload.variants is not None:
        _set_variants(product, payload.variants, ctx.id)
    db.commit()
    return to_out(_load(db, ctx.id, product_id))


@router.post("/{product_id}/approve", response_model=ProductOut)
def approve_product(product_id: UUID, ctx: WorkspaceCtx, db: DbSession):
    product = _load(db, ctx.id, product_id)
    if product.price is None or product.price < 0 or not product.name.strip():
        raise HTTPException(422, "Product needs a name and price before approval")
    product.status = "approved"
    db.commit()
    return to_out(_load(db, ctx.id, product_id))


@router.delete("/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_product(product_id: UUID, ctx: WorkspaceCtx, db: DbSession):
    product = get_scoped(db, Product, product_id, ctx.id, "Product")
    db.delete(product)
    db.commit()


# --- MOCK catalogue import -------------------------------------------------
# Real extraction from Instagram/Facebook/TikTok needs official API approval.
# This endpoint generates clearly-labelled *draft* products from fictional
# sample data so the review/approve workflow can be exercised end to end.

_MOCK_SAMPLES = [
    {
        "name": "Black Skinny Jeans",
        "description": "Stretch denim skinny jeans, high waist.",
        "category": "Jeans",
        "price": Decimal("1500"),
        "tags": ["denim", "jeans", "black"],
        "variants": [("Black", "28", 4), ("Black", "30", 2), ("Black", "32", 0)],
    },
    {
        "name": "Blue Straight Jeans",
        "description": "Classic straight-leg jeans in mid-blue wash.",
        "category": "Jeans",
        "price": Decimal("1400"),
        "tags": ["denim", "jeans", "blue"],
        "variants": [("Blue", "28", 3), ("Blue", "30", 5)],
    },
    {
        "name": "Floral Summer Dress",
        "description": "",  # intentionally missing to exercise "missing fields"
        "category": "Dresses",
        "price": Decimal("2200"),
        "tags": ["dress", "floral"],
        "variants": [("Red", "M", 0), ("Red", "L", 0)],
    },
    {
        "name": "Wrap Midi Dress",
        "description": "Flowy wrap dress, midi length.",
        "category": "Dresses",
        "price": Decimal("2400"),
        "tags": ["dress", "midi"],
        "variants": [("Blue", "M", 2), ("Black", "M", 1), ("Black", "L", 3)],
    },
]


@router.post("/mock-import", response_model=list[ProductOut], status_code=status.HTTP_201_CREATED)
def mock_import(ctx: WorkspaceCtx, db: DbSession):
    """[MOCK] Create sample draft products as if extracted from a connected channel."""
    created = []
    for s in _MOCK_SAMPLES:
        p = Product(
            workspace_id=ctx.id,
            name=s["name"],
            description=s["description"],
            category=s["category"],
            price=s["price"],
            currency=ctx.workspace.currency,
            tags=s["tags"],
            image_urls=[],
            status="draft",
            source="mock_import",
        )
        p.variants = [
            ProductVariant(workspace_id=ctx.id, color=c, size=sz, stock_quantity=q) for c, sz, q in s["variants"]
        ]
        db.add(p)
        created.append(p)
    db.commit()
    return [to_out(_load(db, ctx.id, p.id)) for p in created]
