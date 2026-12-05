"""Catalogue suggestions: category, extra search tags and draft descriptions.

Principles
* Suggestions are never applied automatically; the owner accepts, edits or dismisses each one.
* Only descriptive fields are touched. Price, stock, colours and sizes are never suggested.
* Works offline with curated rules. An LLM (if configured) may only rephrase a description draft that
  was built from the product's own facts, and is rejected if it adds numbers or colours.
* Dismissed suggestions are remembered and not suggested again.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from app.models import Product, ProductInquiry, ProductSuggestion
from app.models._common import utcnow
from app.services.ai.engine import COMMON_COLORS, STOPWORDS, stem, tokenize

# Equivalent shopping words (stems). Swahili words included where commonly used when shopping in Kenya.
SYNONYM_GROUPS: list[set[str]] = [
    {"jean", "denim"},
    {"trouser", "pant", "suruali", "slack"},
    {"dress", "gown", "frock", "gauni"},
    {"sneaker", "trainer", "kick"},
    {"shoe", "footwear", "viatu"},
    {"handbag", "purse", "mkoba"},
    {"tshirt", "tee", "t-shirt"},
    {"necklace", "chain", "pendant"},
    {"jacket", "coat"},
    {"hoodie", "sweatshirt"},
]
# A product called X can also be found under these broader words.
BROADER: dict[str, set[str]] = {
    "jean": {"trouser", "pant"},
    "sneaker": {"shoe"},
    "heel": {"shoe"},
    "sandal": {"shoe"},
    "boot": {"shoe"},
    "handbag": {"bag"},
    "tote": {"bag"},
    "backpack": {"bag"},
    "tshirt": {"top"},
    "tee": {"top"},
    "blouse": {"top"},
    "earring": {"jewelry"},
    "necklace": {"jewelry"},
    "bracelet": {"jewelry"},
    "ring": {"jewelry"},
}
CATEGORY_FOR: dict[str, str] = {
    "jean": "Jeans", "denim": "Jeans", "trouser": "Trousers", "pant": "Trousers", "dress": "Dresses", "gown": "Dresses",
    "skirt": "Skirts", "sneaker": "Shoes", "shoe": "Shoes", "heel": "Shoes", "sandal": "Shoes", "boot": "Shoes",
    "handbag": "Bags", "bag": "Bags", "tote": "Bags", "backpack": "Bags", "purse": "Bags",
    "tshirt": "Tops", "tee": "Tops", "blouse": "Tops", "top": "Tops", "shirt": "Shirts", "jacket": "Jackets",
    "coat": "Jackets", "hoodie": "Hoodies", "sweatshirt": "Hoodies", "necklace": "Jewelry", "earring": "Jewelry",
    "bracelet": "Jewelry", "ring": "Jewelry",
}
DISPLAY: dict[str, str] = {
    "jean": "jeans", "trouser": "trousers", "pant": "pants", "slack": "slacks", "sneaker": "sneakers", "trainer": "trainers",
    "kick": "kicks", "shoe": "shoes", "heel": "heels", "boot": "boots", "sandal": "sandals", "tshirt": "t-shirt",
    "earring": "earrings", "bag": "bag", "top": "top", "jewelry": "jewelry",
}
REQUEST_WINDOW = timedelta(days=90)
MAX_PRODUCTS_PER_TERM = 5


def _display(s: str) -> str:
    return DISPLAY.get(s, s)


def _synonyms(s: str) -> set[str]:
    out: set[str] = set()
    for g in SYNONYM_GROUPS:
        if s in g:
            out |= g
    return out


def _related(s: str) -> set[str]:
    """Synonyms of s, broader words, and synonyms of those broader words (e.g. jeans -> trousers -> suruali)."""
    out = _synonyms(s)
    for b in BROADER.get(s, set()):
        out |= {b} | _synonyms(b)
    out.discard(s)
    return out


def _words(text: str) -> list[str]:
    return [stem(t) for t in tokenize(text) if t not in STOPWORDS and t not in COMMON_COLORS and not t.isdigit()]


def _product_stems(p: Product) -> set[str]:
    return set(_words(" ".join([p.name, p.category or "", " ".join(p.tags or [])])))


# --------------------------------------------------------------------------- individual rules


def suggest_category(p: Product, existing_categories: list[str]) -> tuple[str, str] | None:
    if (p.category or "").strip():
        return None
    existing = {stem(c.lower()): c for c in existing_categories if c}
    for w in _words(p.name):
        if w in existing:
            return existing[w], f'"{w}" in the name matches your existing category "{existing[w]}"'
        mapped = CATEGORY_FOR.get(w)
        if mapped:
            ms = stem(mapped.lower())
            if ms in existing:
                return existing[ms], f'Based on "{w}" in the name (your existing category)'
            return mapped, f'Based on "{w}" in the name'
    return None


def suggest_rule_tags(p: Product, exclude: set[str]) -> tuple[list[str], str] | None:
    have = _product_stems(p)
    extra: list[str] = []
    sources: list[str] = []
    for w in _words(p.name + " " + (p.category or "")):
        rel = sorted(_related(w) - have - exclude)
        if rel:
            sources.append(w)
            for r in rel:
                d = _display(r)
                if d not in extra:
                    extra.append(d)
    if not extra:
        return None
    return extra[:10], "Other words customers use for " + ", ".join(f'"{_display(s)}"' for s in dict.fromkeys(sources))


def draft_description(p: Product) -> str | None:
    if (p.description or "").strip():
        return None
    colors = sorted({v.color.strip() for v in p.variants if v.color and v.color.strip()}, key=str.lower)
    sizes: list[str] = []
    for v in p.variants:
        if v.size and v.size.strip() and v.size.strip() not in sizes:
            sizes.append(v.size.strip())
    parts = [f"{p.name}" + (f" from our {p.category} collection." if p.category else ".")]
    if colors:
        parts.append(f"Comes in {', '.join(colors[:-1]) + ' and ' + colors[-1] if len(colors) > 1 else colors[0]}.")
    if sizes:
        parts.append(f"Sizes: {', '.join(sizes)}.")
    if len(parts) == 1 and not p.category:
        return None  # nothing useful beyond the name
    return " ".join(parts)


def description_is_faithful(p: Product, draft: str, candidate: str) -> bool:
    """Reject rewrites that add numbers or colours that aren't in the product's own facts."""
    nums = lambda t: set(re.findall(r"\d+", t))  # noqa: E731
    if not nums(candidate) <= nums(draft):
        return False
    allowed = {v.color.strip().lower() for v in p.variants if v.color} | set(tokenize(p.name))
    used = {t for t in tokenize(candidate) if t in COMMON_COLORS}
    return used <= allowed


# --------------------------------------------------------------------------- customer requests


def customer_request_tags(db: Session, workspace_id, products: list[Product]) -> dict:
    """{product_id: (Counter of requested words)} for unmatched requests that are synonyms of a product's words."""
    since = utcnow() - REQUEST_WINDOW
    texts = db.scalars(
        select(ProductInquiry.query_text).where(
            ProductInquiry.workspace_id == workspace_id,
            ProductInquiry.matched.is_(False),
            ProductInquiry.created_at >= since,
        )
    ).all()
    asked = Counter()
    for t in texts:
        for w in set(_words(t)):
            asked[w] += 1
    result: dict = defaultdict(Counter)
    for w, n in asked.items():
        matches = []
        for p in products:
            stems = _product_stems(p)
            if w in stems:
                continue  # already findable
            if any(w in _related(s) for s in stems):
                matches.append(p)
        for p in matches[:MAX_PRODUCTS_PER_TERM]:
            result[p.id][w] += n
    return result


# --------------------------------------------------------------------------- generation


def _key(field: str, value) -> str:
    if isinstance(value, list):
        return field + "|" + ",".join(sorted(v.lower() for v in value))
    return field + "|" + str(value).strip().lower()


def generate(db: Session, workspace_id, rewrite=None) -> dict:
    """Recompute pending suggestions for the workspace. Caller commits.

    `rewrite(product, draft) -> str` optionally rephrases description drafts (LLM); its output is
    discarded unless `description_is_faithful`.
    """
    products = list(
        db.scalars(
            select(Product)
            .options(selectinload(Product.variants))
            .where(Product.workspace_id == workspace_id, Product.status != "archived")
        ).all()
    )
    db.execute(delete(ProductSuggestion).where(ProductSuggestion.workspace_id == workspace_id, ProductSuggestion.status == "pending"))
    dismissed = {
        (pid, _key(f, v.get("value")))
        for pid, f, v in db.execute(
            select(ProductSuggestion.product_id, ProductSuggestion.field, ProductSuggestion.value).where(
                ProductSuggestion.workspace_id == workspace_id, ProductSuggestion.status == "dismissed"
            )
        ).all()
    }
    categories = sorted({p.category for p in products if p.category})
    from_requests = customer_request_tags(db, workspace_id, products)
    created = Counter()

    def add(p: Product, field: str, value, reason: str, source: str):
        if (p.id, _key(field, value)) in dismissed:
            return
        db.add(ProductSuggestion(workspace_id=workspace_id, product_id=p.id, field=field, value={"value": value}, reason=reason, source=source))
        created[field] += 1

    for p in products:
        cat = suggest_category(p, categories)
        if cat:
            add(p, "category", cat[0], cat[1], "rules")

        requested = from_requests.get(p.id)
        req_tags: list[str] = []
        if requested:
            req_tags = [_display(w) for w, _ in requested.most_common(10)]
            detail = ", ".join(f'"{_display(w)}" ({n}x)' for w, n in requested.most_common(5))
            add(p, "tags", req_tags, f"Customers asked for {detail} in the last 90 days and the assistant couldn't match it", "customer_requests")

        rule = suggest_rule_tags(p, exclude={stem(t) for t in req_tags})
        if rule:
            add(p, "tags", rule[0], rule[1], "rules")

        draft = draft_description(p)
        if draft:
            text, source = draft, "rules"
            if rewrite is not None:
                try:
                    candidate = (rewrite(p, draft) or "").strip()
                    if candidate and len(candidate) <= 1000 and description_is_faithful(p, draft, candidate):
                        text, source = candidate, "llm"
                except Exception:  # LLM failure must never block suggestions
                    pass
            add(p, "description", text, "Draft written only from this product's name, category, colours and sizes", source)
    return dict(created)


class SuggestionConflict(ValueError):
    pass


def apply(p: Product, s: ProductSuggestion, edited=None) -> None:
    """Apply an accepted suggestion (optionally edited by the owner)."""
    value = edited if edited is not None else s.value.get("value")
    if s.field == "category":
        if (p.category or "").strip():
            raise SuggestionConflict("This product already has a category. Edit the product instead.")
        p.category = str(value).strip()[:100]
    elif s.field == "description":
        if (p.description or "").strip():
            raise SuggestionConflict("This product already has a description. Edit the product instead.")
        p.description = str(value).strip()[:5000]
    elif s.field == "tags":
        tags = list(p.tags or [])
        lowered = {t.lower() for t in tags}
        for t in value if isinstance(value, list) else []:
            t = str(t).strip()[:50]
            if t and t.lower() not in lowered and len(tags) < 50:
                tags.append(t)
                lowered.add(t.lower())
        p.tags = tags
    else:  # pragma: no cover - guarded by the schema
        raise SuggestionConflict("Unsupported field")
