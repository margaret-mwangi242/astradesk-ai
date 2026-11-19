"""Catalogue helpers shared by routes and the AI engine."""

from decimal import Decimal

from app.models import Product, ProductVariant


def missing_fields(product: Product) -> list[str]:
    """Fields the owner should complete before the product is reliable for the AI."""
    missing = []
    if not (product.description or "").strip():
        missing.append("description")
    if not (product.category or "").strip():
        missing.append("category")
    if not product.image_urls:
        missing.append("images")
    if not product.variants:
        missing.append("variants")
    return missing


def total_stock(product: Product) -> int:
    return sum(max(v.stock_quantity, 0) for v in product.variants)


def variant_price(product: Product, variant: ProductVariant | None) -> Decimal:
    if variant is not None and variant.price_override is not None:
        return variant.price_override
    return product.price


def format_price(amount: Decimal, currency: str) -> str:
    symbol = {"KES": "KSh", "USD": "$", "EUR": "€", "GBP": "£", "NGN": "₦", "UGX": "USh", "TZS": "TSh"}.get(
        currency.upper(), currency.upper()
    )
    value = f"{amount:,.0f}" if amount == amount.to_integral() else f"{amount:,.2f}"
    return f"{symbol} {value}" if len(symbol) > 1 else f"{symbol}{value}"
