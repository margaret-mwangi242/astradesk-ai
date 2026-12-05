"""Optional LLM phrasing layer.

The default provider ("local") returns the engine's grounded text unchanged and
makes no network calls. The "gemini" provider is only used when
AI_PROVIDER=gemini and GEMINI_API_KEY are set; it is asked to rephrase the
draft in the assistant's tone WITHOUT adding facts. Any error, timeout or
suspicious output (e.g. a price that is not in the draft) falls back to the
grounded draft.
"""

from __future__ import annotations

import logging
import re

import httpx

from app.core.config import settings
from app.models import Assistant
from app.services.ai.engine import ReplyPlan

log = logging.getLogger(__name__)

_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


class LocalProvider:
    name = "local"

    def phrase(self, plan: ReplyPlan, assistant: Assistant, customer_message: str) -> str:
        return plan.text


class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key: str, model: str):
        self.api_key = api_key
        self.model = model

    def phrase(self, plan: ReplyPlan, assistant: Assistant, customer_message: str) -> str:
        if plan.handover:
            return plan.text  # keep handover messages exactly as configured
        prompt = (
            f"You are {assistant.name}, a customer service assistant. Tone: {assistant.tone}.\n"
            f"Owner instructions: {assistant.instructions}\n\n"
            "Rewrite the DRAFT reply below in that tone. STRICT RULES: do not add, remove or change any "
            "product, price, size, colour, stock status or policy. Do not invent anything. Reply with the "
            "rewritten message only.\n\n"
            f"CUSTOMER: {customer_message}\nDRAFT: {plan.text}"
        )
        try:
            resp = httpx.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
                headers={"x-goog-api-key": self.api_key},
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=15,
            )
            resp.raise_for_status()
            out = resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
        except Exception as exc:  # network, quota, schema...
            log.warning("Gemini phrasing failed, using grounded draft: %s", exc)
            return plan.text
        if not out or not is_faithful(plan.text, out):
            return plan.text
        return out


def is_faithful(draft: str, candidate: str) -> bool:
    """Reject rewrites that introduce numbers (prices/sizes) not present in the draft."""
    draft_nums = {n.replace(",", "") for n in _NUMBER.findall(draft)}
    cand_nums = {n.replace(",", "") for n in _NUMBER.findall(candidate)}
    return cand_nums <= draft_nums


def get_provider():
    if settings.AI_PROVIDER == "gemini" and settings.GEMINI_API_KEY:
        return GeminiProvider(settings.GEMINI_API_KEY, settings.GEMINI_MODEL)
    return LocalProvider()


def get_description_rewriter():
    """Return `rewrite(product, draft) -> str` when an LLM is configured, else None (local drafts are used as-is).

    The caller validates the output (no new numbers or colours) before suggesting it.
    """
    if not (settings.AI_PROVIDER == "gemini" and settings.GEMINI_API_KEY):
        return None

    def rewrite(product, draft: str) -> str:
        prompt = (
            "Rewrite this product description for an online shop in one or two friendly sentences. "
            "Use ONLY the facts given; do not add materials, prices, sizes, colours, quantities or claims.\n\n"
            f"FACTS: {draft}"
        )
        resp = httpx.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{settings.GEMINI_MODEL}:generateContent",
            headers={"x-goog-api-key": settings.GEMINI_API_KEY},
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()

    return rewrite
