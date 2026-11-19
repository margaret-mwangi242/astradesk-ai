"""Inbound provider webhooks (public, signature-verified)."""

import hmac
import json
import logging

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from fastapi.responses import PlainTextResponse
from starlette.concurrency import run_in_threadpool

from app.api.deps import CurrentUser, DbSession
from app.core.config import settings
from app.services import messaging
from app.services import wa_templates
from app.services import whatsapp as wa

log = logging.getLogger(__name__)
router = APIRouter(tags=["webhooks"])

MAX_BODY = 3 * 1024 * 1024  # Meta caps payloads at 3 MB


def _require_enabled() -> None:
    if not wa.is_configured():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")


@router.get("/api/webhooks/whatsapp", response_class=PlainTextResponse)
def whatsapp_verify(
    mode: str = Query(default="", alias="hub.mode"),
    token: str = Query(default="", alias="hub.verify_token"),
    challenge: str = Query(default="", alias="hub.challenge"),
):
    """Meta calls this once when the webhook URL is registered."""
    _require_enabled()
    if mode == "subscribe" and hmac.compare_digest(token, settings.WHATSAPP_VERIFY_TOKEN or ""):
        return PlainTextResponse(challenge[:200])
    raise HTTPException(status.HTTP_403_FORBIDDEN, "Verification failed")


@router.post("/api/webhooks/whatsapp")
async def whatsapp_webhook(request: Request, db: DbSession):
    _require_enabled()
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Payload too large")
    if not wa.verify_signature(raw, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid signature")
    try:
        payload = json.loads(raw)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid JSON") from exc
    messages, statuses = wa.parse_webhook(payload)
    outcomes = {}
    # Each item is processed and committed independently so one bad item can't drop the rest.
    for m in messages:
        try:
            r = await _run(messaging.process_inbound, db, m)
        except Exception:
            log.exception("whatsapp inbound failed (%s)", m.message_id)
            db.rollback()
            r = "error"
        outcomes[r] = outcomes.get(r, 0) + 1
    for s in statuses:
        try:
            r = await _run(messaging.process_status, db, s)
        except Exception:
            log.exception("whatsapp status failed (%s)", s.message_id)
            db.rollback()
            r = "error"
        outcomes[f"status_{r}"] = outcomes.get(f"status_{r}", 0) + 1
    for value in wa.parse_template_updates(payload):
        try:
            n = wa_templates.apply_status_update(db, value)
            db.commit()
            r = "updated" if n else "unknown"
        except Exception:
            log.exception("template status update failed")
            db.rollback()
            r = "error"
        outcomes[f"template_{r}"] = outcomes.get(f"template_{r}", 0) + 1
    # Always 200 once the signature is valid, otherwise Meta keeps retrying for up to 7 days.
    return Response(content=json.dumps({"ok": True, "outcomes": outcomes}), media_type="application/json")


async def _run(fn, *args):
    return await run_in_threadpool(fn, *args)


@router.get("/api/integrations")
def integrations_status(_user: CurrentUser):
    """What the dashboard needs to show setup state. Never returns secrets."""
    return {
        "whatsapp": {
            "enabled": settings.WHATSAPP_ENABLED,
            "configured": wa.is_configured(),
            "webhook_url": f"{settings.PUBLIC_BASE_URL.rstrip('/')}/api/webhooks/whatsapp",
            "allowed_phone_number_ids": sorted(wa.allowed_phone_number_ids()),
            "graph_version": settings.WHATSAPP_GRAPH_VERSION,
        }
    }
