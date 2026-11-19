"""CSV catalogue import.

Layout: one row per variant. Rows sharing a product name (case-insensitive) are
grouped into one product. Only `name` and `price` are required.

Columns (aliases in brackets):
  name [title, product, product name], price [unit price, amount],
  description [details], category [type, collection], tags,
  image_urls [images, image, image url, image_url], color [colour],
  size, stock [qty, quantity, inventory, stock quantity], sku,
  variant_price [variant price]

`parse_csv` is pure (no DB) so it is easy to test; `apply_import` writes.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import Product, ProductVariant

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 5000
MAX_PRODUCTS = 1000

ALIASES = {
    "name": {"name", "title", "product", "product name", "product_name"},
    "price": {"price", "unit price", "unit_price", "amount"},
    "description": {"description", "details", "body"},
    "category": {"category", "type", "product type", "collection"},
    "tags": {"tags", "tag", "keywords"},
    "image_urls": {"image_urls", "image urls", "images", "image", "image url", "image_url", "photo", "photos"},
    "color": {"color", "colour"},
    "size": {"size"},
    "stock": {"stock", "qty", "quantity", "inventory", "stock quantity", "stock_quantity"},
    "sku": {"sku", "code", "product code"},
    "variant_price": {"variant_price", "variant price"},
}
_LOOKUP = {alias: key for key, aliases in ALIASES.items() for alias in aliases}


class CsvImportError(ValueError):
    """The file as a whole can't be imported (bad encoding, no header, too big...)."""


@dataclass
class RowError:
    row: int  # 1-based line number in the file (header = 1)
    message: str


@dataclass
class ParsedVariant:
    color: str | None
    size: str | None
    stock_quantity: int
    sku: str | None
    price_override: Decimal | None


@dataclass
class ParsedProduct:
    name: str
    price: Decimal
    description: str = ""
    category: str = ""
    tags: list[str] = field(default_factory=list)
    image_urls: list[str] = field(default_factory=list)
    variants: list[ParsedVariant] = field(default_factory=list)
    rows: list[int] = field(default_factory=list)


@dataclass
class ParseResult:
    products: list[ParsedProduct]
    errors: list[RowError]
    warnings: list[RowError]
    columns: list[str]
    ignored_columns: list[str]


# --------------------------------------------------------------------------- parsing


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise CsvImportError("Could not read the file. Save it as CSV (UTF-8).")


def _price(value: str) -> Decimal:
    # Accept "KSh 1,500", "$12.50", "1 500", "1500.00"
    cleaned = re.sub(r"[^\d.,\-]", "", value.strip())
    if cleaned.count(",") and cleaned.count("."):
        cleaned = cleaned.replace(",", "")
    elif cleaned.count(",") == 1 and len(cleaned.split(",")[1]) in (1, 2):
        cleaned = cleaned.replace(",", ".")  # decimal comma: "12,50"
    else:
        cleaned = cleaned.replace(",", "")
    try:
        d = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"'{value}' is not a valid price") from exc
    if d < 0 or d >= Decimal("10000000000"):
        raise ValueError(f"price {value} is out of range")
    return d.quantize(Decimal("0.01"))


def _split_list(value: str, seps: str) -> list[str]:
    return [p.strip() for p in re.split(f"[{re.escape(seps)}]", value) if p.strip()]


def _clip(value: str, n: int) -> str:
    return value.strip()[:n]


def parse_csv(raw: bytes) -> ParseResult:
    if len(raw) > MAX_BYTES:
        raise CsvImportError("File is larger than 2 MB. Split it into smaller files.")
    text = _decode(raw)
    if not text.strip():
        raise CsvImportError("The file is empty.")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    try:
        header = next(reader)
    except StopIteration as exc:
        raise CsvImportError("The file has no header row.") from exc

    col_map: dict[int, str] = {}
    ignored = []
    for idx, h in enumerate(header):
        key = _LOOKUP.get(h.strip().lower().replace("-", " "))
        if key and key not in col_map.values():
            col_map[idx] = key
        elif h.strip():
            ignored.append(h.strip())
    if "name" not in col_map.values() or "price" not in col_map.values():
        raise CsvImportError("The header must include 'name' and 'price' columns. Download the template for an example.")

    errors: list[RowError] = []
    warnings: list[RowError] = []
    grouped: dict[str, ParsedProduct] = {}

    for line_no, row in enumerate(reader, start=2):
        if line_no - 1 > MAX_ROWS:
            raise CsvImportError(f"Too many rows (max {MAX_ROWS}).")
        if not any(cell.strip() for cell in row):
            continue
        rec = {key: (row[idx] if idx < len(row) else "").strip() for idx, key in col_map.items()}
        name = _clip(rec.get("name", ""), 200)
        if not name:
            errors.append(RowError(line_no, "Missing product name"))
            continue
        try:
            price = _price(rec.get("price", "")) if rec.get("price") else None
            variant_price = _price(rec["variant_price"]) if rec.get("variant_price") else None
            stock_raw = rec.get("stock", "")
            stock = int(Decimal(stock_raw.replace(",", ""))) if stock_raw else 0
            if stock < 0 or stock > 1_000_000:
                raise ValueError(f"stock {stock_raw} is out of range")
        except (ValueError, InvalidOperation) as exc:
            errors.append(RowError(line_no, str(exc) if str(exc) else "Invalid number"))
            continue

        images = _split_list(rec.get("image_urls", ""), " ;|\n")
        bad = [u for u in images if not re.match(r"^https?://\S+$", u, re.I)]
        if bad:
            errors.append(RowError(line_no, f"Image URL must start with http:// or https:// ({bad[0][:60]})"))
            continue

        key = name.lower()
        product = grouped.get(key)
        if product is None:
            if price is None:
                errors.append(RowError(line_no, f"Missing price for '{name}'"))
                continue
            if len(grouped) >= MAX_PRODUCTS:
                raise CsvImportError(f"Too many products (max {MAX_PRODUCTS}).")
            product = ParsedProduct(name=name, price=price)
            grouped[key] = product
        elif price is not None and price != product.price:
            warnings.append(
                RowError(line_no, f"'{name}' has a different price than its first row; used {product.price} "
                         "(use a variant_price column for per-variant prices)")
            )
        product.rows.append(line_no)
        # Product-level fields: first non-empty value wins.
        if not product.description and rec.get("description"):
            product.description = _clip(rec["description"], 5000)
        if not product.category and rec.get("category"):
            product.category = _clip(rec["category"], 100)
        for t in _split_list(rec.get("tags", ""), ",;|"):
            if t[:50] not in product.tags and len(product.tags) < 50:
                product.tags.append(t[:50])
        for u in images:
            if u not in product.image_urls and len(product.image_urls) < 20:
                product.image_urls.append(u[:2000])

        color = _clip(rec.get("color", ""), 50) or None
        size = _clip(rec.get("size", ""), 30) or None
        has_variant_data = color or size or rec.get("stock") or rec.get("sku") or variant_price is not None
        if has_variant_data:
            dup = next((v for v in product.variants if (v.color or "").lower() == (color or "").lower()
                        and (v.size or "").lower() == (size or "").lower()), None)
            if dup:
                warnings.append(RowError(line_no, f"Duplicate variant for '{name}' ({color or '-'} / {size or '-'}); stock added together"))
                dup.stock_quantity = min(dup.stock_quantity + stock, 1_000_000)
            elif len(product.variants) >= 200:
                errors.append(RowError(line_no, f"'{name}' has more than 200 variants"))
            else:
                product.variants.append(
                    ParsedVariant(color=color, size=size, stock_quantity=stock,
                                  sku=_clip(rec.get("sku", ""), 100) or None, price_override=variant_price)
                )

    return ParseResult(
        products=list(grouped.values()),
        errors=errors,
        warnings=warnings,
        columns=sorted(set(col_map.values())),
        ignored_columns=ignored,
    )


# --------------------------------------------------------------------------- applying


@dataclass
class PlannedItem:
    product: ParsedProduct
    action: str  # create | update | skip
    existing_id: UUID | None = None


def plan_import(db: Session, workspace_id: UUID, parsed: ParseResult, on_duplicate: str) -> list[PlannedItem]:
    names = [p.name.lower() for p in parsed.products]
    existing = {}
    if names:
        rows = db.execute(
            select(func.lower(Product.name), Product.id).where(
                Product.workspace_id == workspace_id, func.lower(Product.name).in_(names)
            )
        ).all()
        existing = {n: pid for n, pid in rows}
    plan = []
    for p in parsed.products:
        pid = existing.get(p.name.lower())
        if pid is None:
            plan.append(PlannedItem(p, "create"))
        else:
            plan.append(PlannedItem(p, "update" if on_duplicate == "update" else "skip", pid))
    return plan


def apply_import(db: Session, workspace_id: UUID, currency: str, plan: list[PlannedItem]) -> None:
    """Create drafts / update existing products. Caller commits."""
    for item in plan:
        p = item.product
        if item.action == "create":
            product = Product(
                workspace_id=workspace_id,
                name=p.name,
                description=p.description,
                category=p.category,
                price=p.price,
                currency=currency,
                tags=p.tags,
                image_urls=p.image_urls,
                status="draft",
                source="csv_import",
            )
            product.variants = [
                ProductVariant(workspace_id=workspace_id, color=v.color, size=v.size, stock_quantity=v.stock_quantity,
                               sku=v.sku, price_override=v.price_override)
                for v in p.variants
            ]
            db.add(product)
        elif item.action == "update":
            product = db.scalar(
                select(Product).options(selectinload(Product.variants))
                .where(Product.id == item.existing_id, Product.workspace_id == workspace_id)
            )
            if product is None:
                continue
            product.price = p.price
            if p.description:
                product.description = p.description
            if p.category:
                product.category = p.category
            if p.tags:
                product.tags = p.tags
            if p.image_urls:
                product.image_urls = p.image_urls
            if p.variants:
                # Keep ids of variants that still exist (matched on colour + size).
                by_key = {((v.color or "").lower(), (v.size or "").lower()): v for v in product.variants}
                new_variants = []
                for v in p.variants:
                    obj = by_key.get(((v.color or "").lower(), (v.size or "").lower()))
                    if obj is None:
                        obj = ProductVariant(workspace_id=workspace_id)
                    obj.color, obj.size, obj.stock_quantity = v.color, v.size, v.stock_quantity
                    obj.sku, obj.price_override = v.sku, v.price_override
                    new_variants.append(obj)
                product.variants = new_variants
