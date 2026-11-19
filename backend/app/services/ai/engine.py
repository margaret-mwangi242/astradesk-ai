"""Catalogue-grounded reply planning.

The engine decides *what* to say using only verified workspace data:
approved products, their variants/stock, and the owner's written policies.
An optional LLM provider may later rephrase the reply, but it never
introduces facts (see providers.py).

Rules enforced here:
* Only products with status "approved" are ever mentioned.
* A product is only described as available when a variant with stock > 0
  exists. Products without variants have unverifiable availability.
* Alternatives are only recommended when their availability is verified.
* Anything the engine cannot answer from data is handed over to a human.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import Assistant, Product, ProductVariant, Workspace
from app.services.catalogue import format_price, variant_price

COMMON_COLORS = {
    "black", "white", "blue", "red", "green", "yellow", "pink", "purple", "brown",
    "grey", "gray", "beige", "navy", "orange", "maroon", "gold", "silver", "cream",
}
LETTER_SIZES = {"xxs", "xs", "s", "m", "l", "xl", "xxl", "xxxl", "small", "medium", "large"}
SIZE_ALIASES = {"small": "s", "medium": "m", "large": "l"}

STOPWORDS = {
    "a", "an", "the", "do", "does", "you", "your", "have", "has", "any", "in", "on", "of", "for",
    "is", "are", "it", "this", "that", "i", "im", "i'm", "me", "my", "we", "want", "need", "looking",
    "like", "would", "could", "can", "please", "pls", "plz", "size", "sizes", "color", "colour",
    "colors", "colours", "available", "availability", "stock", "with", "and", "or", "to", "what",
    "how", "much", "price", "cost", "costs", "there", "some", "get", "buy", "still", "sell",
    "selling", "be", "hi", "hello", "hey", "about", "which", "show", "see", "picture", "pictures",
    "photo", "photos", "one", "ones", "also", "got", "kindly", "habari", "sasa", "at", "by", "so",
    "they", "them", "just", "really", "much?", "know", "tell", "if",
}
GREETINGS = {"hi", "hello", "hey", "habari", "sasa", "mambo", "niaje", "good morning", "good afternoon", "good evening"}
THANKS = {"thanks", "thank you", "asante", "thx", "ok thanks", "great thanks"}
CATALOGUE_WORDS = {"catalogue", "catalog", "products", "what do you sell", "what you sell", "menu", "items"}
PRODUCT_QUESTION_HINTS = ("do you have", "available", "in stock", "how much", "price", "do you sell", "looking for")

POLICY_TOPICS = {
    "delivery": ("delivery", "deliver", "shipping", "ship", "courier"),
    "returns": ("return", "returns", "exchange", "refund policy"),
    "payment": ("payment", "pay", "mpesa", "m-pesa", "card", "cash"),
    "hours": ("open", "opening", "hours", "close", "closing"),
    "location": ("location", "located", "where are you", "shop address", "address"),
}

TONE_YES = {"friendly": "Yes! ", "professional": "Yes, ", "playful": "Great news! ", "concise": ""}
TONE_SORRY = {
    "friendly": "Sorry, ",
    "professional": "Unfortunately, ",
    "playful": "Oh no, ",
    "concise": "",
}


@dataclass
class InquiryRecord:
    query_text: str
    product_id: UUID | None
    requested_color: str | None
    requested_size: str | None
    matched: bool
    in_stock: bool


@dataclass
class ReplyPlan:
    intent: str
    text: str
    handover: bool = False
    handover_reason: str | None = None
    product_ids: list[UUID] = field(default_factory=list)
    inquiries: list[InquiryRecord] = field(default_factory=list)
    facts: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- helpers


def stem(word: str) -> str:
    if len(word) > 4 and word.endswith("es") and word[:-2].endswith(("ss", "sh", "ch", "x")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9][a-z0-9'\-]*", text.lower())


def _contains_phrase(text: str, phrase: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", text) is not None


def _norm_size(s: str | None) -> str | None:
    if s is None:
        return None
    s = s.strip().lower()
    return SIZE_ALIASES.get(s, s)


def extract_color(text: str, known_colors: set[str]) -> str | None:
    for tok in tokenize(text):
        if tok in known_colors:
            return tok
    return None


def extract_size(text: str, known_sizes: set[str]) -> str | None:
    lowered = text.lower()
    m = re.search(r"\bsize\s*[:#]?\s*([a-z0-9]{1,6})\b", lowered)
    if m:
        return _norm_size(m.group(1))
    for tok in tokenize(lowered):
        norm = _norm_size(tok)
        # Single letters ("s", "m", "l") are too ambiguous without the word "size".
        if norm in known_sizes and (len(tok) > 1 or tok.isdigit()):
            if tok.isdigit() or tok in LETTER_SIZES:
                return norm
    return None


def _product_fields(p: Product) -> tuple[set[str], set[str]]:
    strong = {stem(t) for t in tokenize(" ".join([p.name, p.category or "", " ".join(p.tags or [])]))}
    weak = {stem(t) for t in tokenize(p.description or "")}
    return strong, weak


def _variant_label(v: ProductVariant) -> str:
    parts = [x for x in (v.color, f"size {v.size}" if v.size else None) if x]
    return " ".join(parts) if parts else "standard"


def _variant_matches(v: ProductVariant, color: str | None, size: str | None) -> bool:
    if color and (v.color or "").lower() != color:
        return False
    if size and _norm_size(v.size) != size:
        return False
    return True


def _summarise_options(variants: list[ProductVariant]) -> str:
    colors = sorted({v.color for v in variants if v.color})
    sizes = []
    for v in variants:
        if v.size and v.size not in sizes:
            sizes.append(v.size)
    bits = []
    if colors:
        bits.append("colours: " + ", ".join(colors))
    if sizes:
        bits.append("sizes: " + ", ".join(sizes))
    return "; ".join(bits)


# --------------------------------------------------------------------------- engine


class ReplyEngine:
    def __init__(self, db: Session, workspace: Workspace, assistant: Assistant):
        self.db = db
        self.workspace = workspace
        self.assistant = assistant
        self.tone = assistant.tone if assistant.tone in TONE_YES else "friendly"
        self._products: list[Product] | None = None

    # -- data -------------------------------------------------------------
    @property
    def products(self) -> list[Product]:
        if self._products is None:
            self._products = list(
                self.db.scalars(
                    select(Product)
                    .options(selectinload(Product.variants))
                    .where(Product.workspace_id == self.workspace.id, Product.status == "approved")
                ).all()
            )
        return self._products

    def _price(self, p: Product, v: ProductVariant | None = None) -> str:
        return format_price(variant_price(p, v), p.currency)

    # -- public -------------------------------------------------------------
    def plan(self, message: str) -> ReplyPlan:
        text = message.strip()
        lowered = text.lower()

        handover_kw = self._handover_keyword(lowered)
        if handover_kw:
            return ReplyPlan(
                intent="handover",
                text=self.assistant.fallback_message,
                handover=True,
                handover_reason=f'Customer asked for a human ("{handover_kw}")',
            )

        product_plan = self._product_reply(text)
        if product_plan is not None:
            return product_plan

        policy_plan = self._policy_reply(lowered)
        if policy_plan is not None:
            return policy_plan

        tokens = tokenize(lowered)
        if any(_contains_phrase(lowered, g) for g in GREETINGS) and len(tokens) <= 4:
            return ReplyPlan(intent="greeting", text=self.assistant.greeting_message)

        if any(_contains_phrase(lowered, t) for t in THANKS) and len(tokens) <= 5:
            return ReplyPlan(intent="thanks", text="You're welcome! Let me know if there's anything else I can help with.")

        if any(_contains_phrase(lowered, w) for w in CATALOGUE_WORDS):
            categories = sorted({p.category for p in self.products if p.category})
            if categories:
                return ReplyPlan(
                    intent="catalogue_overview",
                    text=f"We currently offer: {', '.join(categories)}. What are you looking for?",
                    facts=[f"categories: {', '.join(categories)}"],
                )

        inquiries = []
        if any(h in lowered for h in PRODUCT_QUESTION_HINTS):
            inquiries.append(InquiryRecord(text, None, None, None, matched=False, in_stock=False))
        return ReplyPlan(
            intent="unknown",
            text=self.assistant.fallback_message,
            handover=True,
            handover_reason="The assistant could not answer from the approved catalogue or policies",
            inquiries=inquiries,
        )

    # -- intents ------------------------------------------------------------
    def _handover_keyword(self, lowered: str) -> str | None:
        for kw in self.assistant.handover_keywords or []:
            kw = (kw or "").strip().lower()
            if kw and _contains_phrase(lowered, kw):
                return kw
        return None

    def _policy_reply(self, lowered: str) -> ReplyPlan | None:
        topic = next((t for t, kws in POLICY_TOPICS.items() if any(_contains_phrase(lowered, k) for k in kws)), None)
        if topic is None:
            return None
        policies = (self.assistant.business_policies or "").strip()
        keywords = POLICY_TOPICS[topic]
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", policies) if s.strip()]
        relevant = [s for s in sentences if any(_contains_phrase(s.lower(), k) for k in keywords)]
        if not relevant:
            return ReplyPlan(
                intent=f"policy_{topic}",
                text=self.assistant.fallback_message,
                handover=True,
                handover_reason=f"No {topic} policy has been configured",
            )
        return ReplyPlan(intent=f"policy_{topic}", text=" ".join(relevant[:3]), facts=relevant[:3])

    def _product_reply(self, text: str) -> ReplyPlan | None:
        products = self.products
        if not products:
            return None
        all_variants = [v for p in products for v in p.variants]
        known_colors = COMMON_COLORS | {(v.color or "").lower() for v in all_variants if v.color}
        known_sizes = {_norm_size(v.size) for v in all_variants if v.size}
        color = extract_color(text, known_colors)
        size = extract_size(text, known_sizes)

        query_terms = {
            stem(t)
            for t in tokenize(text)
            if t not in STOPWORDS and t not in known_colors and _norm_size(t) not in known_sizes and not t.isdigit()
        }
        if not query_terms:
            return None

        scored: list[tuple[int, Product]] = []
        for p in products:
            strong, weak = _product_fields(p)
            strong_hits = len(query_terms & strong)
            if strong_hits == 0:
                continue
            score = strong_hits * 3 + len(query_terms & weak)
            # Prefer products whose name also mentions the requested colour.
            if color and color in {t.lower() for t in tokenize(p.name)}:
                score += 1
            scored.append((score, p))
        if not scored:
            return None

        scored.sort(key=lambda x: x[0], reverse=True)
        best = scored[0][0]
        top = [p for s, p in scored if s >= best - 1][:3]

        available: list[tuple[Product, list[ProductVariant]]] = []
        for p in top:
            matching = [v for v in p.variants if _variant_matches(v, color, size)]
            in_stock = [v for v in matching if v.stock_quantity > 0]
            if in_stock:
                available.append((p, in_stock))

        # Demand tracking: one record per product offered, or the best match if nothing is in stock.
        if available:
            inquiries = [InquiryRecord(text, p.id, color, size, matched=True, in_stock=True) for p, _ in available]
        else:
            inquiries = [InquiryRecord(text, top[0].id, color, size, matched=True, in_stock=False)]

        if available:
            return self._available_reply(available, color, size, inquiries)

        # Products without variants: availability cannot be verified.
        unverifiable = [p for p in top if not p.variants]
        if unverifiable:
            p = unverifiable[0]
            return ReplyPlan(
                intent="product_inquiry",
                text=(
                    f"We have {p.name} listed at {self._price(p)}. "
                    "I'll ask a team member to confirm availability for you."
                ),
                handover=True,
                handover_reason=f"Availability for '{p.name}' is not recorded in the catalogue",
                product_ids=[p.id],
                inquiries=inquiries,
                facts=[f"{p.name}: price {self._price(p)}, stock unknown"],
            )

        return self._unavailable_reply(top[0], color, size, inquiries)

    def _describe_request(self, color: str | None, size: str | None, product: Product | None = None) -> str:
        bits = []
        # Don't repeat the colour when the product name already says it ("Black Jeans black").
        if color and not (product and color in {t.lower() for t in tokenize(product.name)}):
            bits.append(color)
        if size:
            bits.append(f"in size {size.upper() if size.isalpha() else size}")
        return " ".join(bits)

    def _available_reply(self, available, color, size, inquiries) -> ReplyPlan:
        yes = TONE_YES[self.tone]
        lines, facts, ids = [], [], []
        for p, variants in available:
            prices = sorted({variant_price(p, v) for v in variants})
            price_txt = format_price(prices[0], p.currency)
            if len(prices) > 1:
                price_txt = f"from {price_txt}"
            if color or size:
                lines.append(f"{p.name} {self._describe_request(color, size, p)} for {price_txt}".replace("  ", " "))
            else:
                opts = _summarise_options(variants)
                lines.append(f"{p.name} for {price_txt}" + (f" ({opts})" if opts else ""))
            facts.append(f"{p.name}: {price_txt}; in stock: " + ", ".join(_variant_label(v) for v in variants))
            ids.append(p.id)

        if len(lines) == 1:
            body = f"{yes}We have {lines[0]}."
        else:
            body = f"{yes}We have these available:\n" + "\n".join(f"• {line}" for line in lines)
        has_images = any(p.image_urls for p, _ in available)
        follow = (
            "Would you like to see pictures of the available styles?"
            if has_images
            else ("Would you like more details?" if len(lines) == 1 else "Would you like more details on any of these?")
        )
        return ReplyPlan(
            intent="product_inquiry",
            text=f"{body} {follow}" if len(lines) == 1 else f"{body}\n{follow}",
            product_ids=ids,
            inquiries=inquiries,
            facts=facts,
        )

    def _unavailable_reply(self, product: Product, color, size, inquiries) -> ReplyPlan:
        sorry = TONE_SORRY[self.tone]
        requested = self._describe_request(color, size, product)
        what = f"{product.name} {requested}".strip()
        parts = [f"{sorry}{what} is currently out of stock."]
        facts = [f"{what}: out of stock"]
        ids = [product.id]

        # Other in-stock variants of the same product.
        other_variants = [v for v in product.variants if v.stock_quantity > 0]
        if other_variants:
            parts.append(f"It is available in {', '.join(_variant_label(v) for v in other_variants[:6])}.")
            facts.append(f"{product.name} in stock: " + ", ".join(_variant_label(v) for v in other_variants))

        alternatives = self._alternatives(product, color, size)
        if alternatives:
            alt_txt = "; ".join(
                f"{p.name} ({_summarise_options(vs) or 'in stock'}) for {self._price(p, vs[0])}" for p, vs in alternatives
            )
            parts.append(f"We have similar items available: {alt_txt}.")
            facts.extend(f"alternative {p.name}: in stock" for p, _ in alternatives)
            ids.extend(p.id for p, _ in alternatives)

        if other_variants or alternatives:
            parts.append(
                "Would you like to see the pictures?"
                if any(p.image_urls for p, _ in alternatives) or product.image_urls
                else "Would you like more details?"
            )
        else:
            parts.append("I've noted your interest so the team knows there is demand for it.")
        return ReplyPlan(
            intent="product_inquiry",
            text=" ".join(parts),
            product_ids=ids,
            inquiries=inquiries,
            facts=facts,
        )

    def _alternatives(self, product: Product, color: str | None, size: str | None, limit: int = 2):
        """Approved, in-stock products similar to `product` (same category or shared tags)."""
        tags = {t.lower() for t in product.tags or []}
        candidates = []
        for p in self.products:
            if p.id == product.id:
                continue
            same_cat = product.category and p.category and p.category.lower() == product.category.lower()
            shared = len(tags & {t.lower() for t in p.tags or []})
            if not same_cat and shared == 0:
                continue
            # Respect the requested size (customer needs it to fit); colour is a soft preference.
            vs = [v for v in p.variants if v.stock_quantity > 0 and _variant_matches(v, None, size)]
            if not vs:
                continue
            color_bonus = 1 if color and any((v.color or "").lower() == color for v in vs) else 0
            candidates.append(((2 if same_cat else 0) + shared + color_bonus, p, vs))
        candidates.sort(key=lambda x: x[0], reverse=True)
        return [(p, vs) for _, p, vs in candidates[:limit]]
