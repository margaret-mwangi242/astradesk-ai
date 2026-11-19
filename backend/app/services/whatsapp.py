"""WhatsApp Cloud API adapter (Meta).

Reference (checked 2026-11-19):
* Webhook verify: GET ?hub.mode=subscribe&hub.verify_token=...&hub.challenge=... -> echo challenge.
* Webhook POST signed with `X-Hub-Signature-256: sha256=<hex>` = HMAC-SHA256(app secret, raw body).
* Send: POST {base}/{version}/{phone_number_id}/messages, Bearer token,
  {"messaging_product": "whatsapp", "recipient_type": "individual", "to": "+254...", "type": "text", "text": {...}}.
  Users without a phone number are addressed by business-scoped user id via "recipient".
* Free-form messages only within 24 h of the customer's last message (error 131047 otherwise).
* Meta retries webhooks for up to 7 days: dedupe on message id.

Credentials live only in environment variables. Tests swap the HTTP transport via `set_transport`.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import httpx

from app.core.config import settings

log = logging.getLogger(__name__)

SERVICE_WINDOW = timedelta(hours=24)
BSUID_PREFIX = "bsuid:"

_transport: httpx.BaseTransport | None = None


def set_transport(transport: httpx.BaseTransport | None) -> None:
    """Testing hook: route Graph API calls through a mock transport."""
    global _transport
    _transport = transport


def allowed_phone_number_ids() -> set[str]:
    return {x.strip() for x in settings.WHATSAPP_PHONE_NUMBER_IDS.split(",") if x.strip()}


def is_configured() -> bool:
    return bool(
        settings.WHATSAPP_ENABLED
        and settings.WHATSAPP_ACCESS_TOKEN
        and settings.WHATSAPP_APP_SECRET
        and settings.WHATSAPP_VERIFY_TOKEN
    )


def verify_signature(raw_body: bytes, header: str | None) -> bool:
    secret = settings.WHATSAPP_APP_SECRET
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[len("sha256="):].strip().lower())


# --------------------------------------------------------------------------- inbound parsing


@dataclass
class InboundMessage:
    phone_number_id: str
    message_id: str
    sender_key: str  # phone (wa_id/from) or "bsuid:<id>"
    sender_name: str | None
    type: str
    text: str | None
    timestamp: datetime | None


@dataclass
class StatusUpdate:
    phone_number_id: str
    message_id: str
    status: str
    error: str | None


def _ts(value) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc)
    except (TypeError, ValueError):
        return None


def parse_webhook(payload: dict) -> tuple[list[InboundMessage], list[StatusUpdate]]:
    """Extract messages and status updates; ignores anything it doesn't understand."""
    messages: list[InboundMessage] = []
    statuses: list[StatusUpdate] = []
    if not isinstance(payload, dict) or payload.get("object") != "whatsapp_business_account":
        return messages, statuses
    for entry in payload.get("entry") or []:
        for change in (entry or {}).get("changes") or []:
            if (change or {}).get("field") != "messages":
                continue
            value = change.get("value") or {}
            pnid = str((value.get("metadata") or {}).get("phone_number_id") or "")
            if not pnid:
                continue
            names = {}
            for c in value.get("contacts") or []:
                name = ((c or {}).get("profile") or {}).get("name")
                for key in (c.get("wa_id"), c.get("user_id")):
                    if key:
                        names[str(key)] = name
            for m in value.get("messages") or []:
                if not isinstance(m, dict) or not m.get("id"):
                    continue
                phone = m.get("from")
                bsuid = m.get("from_user_id")
                sender = str(phone) if phone else (f"{BSUID_PREFIX}{bsuid}" if bsuid else None)
                if sender is None:
                    continue
                mtype = str(m.get("type") or "unknown")
                text = None
                if mtype == "text":
                    text = ((m.get("text") or {}).get("body") or "").strip() or None
                elif mtype == "button":
                    text = ((m.get("button") or {}).get("text") or "").strip() or None
                elif mtype == "interactive":
                    inter = m.get("interactive") or {}
                    reply = inter.get("button_reply") or inter.get("list_reply") or {}
                    text = (reply.get("title") or "").strip() or None
                messages.append(
                    InboundMessage(
                        phone_number_id=pnid,
                        message_id=str(m["id"]),
                        sender_key=sender,
                        sender_name=names.get(str(phone)) or names.get(str(bsuid)),
                        type=mtype,
                        text=text,
                        timestamp=_ts(m.get("timestamp")),
                    )
                )
            for st in value.get("statuses") or []:
                if not isinstance(st, dict) or not st.get("id") or not st.get("status"):
                    continue
                err = None
                if st.get("errors"):
                    e = st["errors"][0] or {}
                    err = f"{e.get('code', '')} {e.get('title') or e.get('message') or ''}".strip()
                statuses.append(StatusUpdate(pnid, str(st["id"]), str(st["status"]), err))
    return messages, statuses


def parse_template_updates(payload: dict) -> list[dict]:
    """Values of `message_template_status_update` changes."""
    out: list[dict] = []
    if not isinstance(payload, dict) or payload.get("object") != "whatsapp_business_account":
        return out
    for entry in payload.get("entry") or []:
        for change in (entry or {}).get("changes") or []:
            if (change or {}).get("field") == "message_template_status_update" and isinstance(change.get("value"), dict):
                out.append(change["value"])
    return out


# --------------------------------------------------------------------------- outbound


class WhatsAppError(Exception):
    pass


def _client() -> httpx.Client:
    return httpx.Client(
        base_url=f"{settings.WHATSAPP_API_BASE.rstrip('/')}/{settings.WHATSAPP_GRAPH_VERSION}",
        headers={"Authorization": f"Bearer {settings.WHATSAPP_ACCESS_TOKEN}"},
        timeout=10,
        transport=_transport,
    )


def _error_text(resp: httpx.Response) -> str:
    try:
        err = resp.json().get("error") or {}
        code = err.get("code")
        msg = err.get("message") or resp.text[:200]
        if code == 131047:
            return "131047: outside the 24-hour window - a template message is required"
        return f"{code}: {msg}" if code else msg
    except ValueError:
        return f"HTTP {resp.status_code}"


def send_text(phone_number_id: str, recipient_key: str, body: str) -> str:
    """Send a text message; returns the WhatsApp message id. Raises WhatsAppError."""
    if not is_configured():
        raise WhatsAppError("WhatsApp integration is not enabled on this server")
    payload: dict = {"messaging_product": "whatsapp", "recipient_type": "individual", "type": "text",
                     "text": {"preview_url": False, "body": body[:4096]}}
    if recipient_key.startswith(BSUID_PREFIX):
        payload["recipient"] = recipient_key[len(BSUID_PREFIX):]
    else:
        payload["to"] = recipient_key if recipient_key.startswith("+") else f"+{recipient_key}"
    try:
        with _client() as c:
            resp = c.post(f"/{phone_number_id}/messages", json=payload)
    except httpx.HTTPError as exc:
        raise WhatsAppError(f"network error: {exc.__class__.__name__}") from exc
    if resp.status_code >= 400:
        raise WhatsAppError(_error_text(resp))
    try:
        return str(resp.json()["messages"][0]["id"])
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise WhatsAppError("unexpected response from WhatsApp") from exc


def lookup_phone_number(phone_number_id: str) -> dict:
    """Fetch display number / verified name to confirm the token can use this number."""
    if not is_configured():
        raise WhatsAppError("WhatsApp integration is not enabled on this server")
    try:
        with _client() as c:
            resp = c.get(f"/{phone_number_id}", params={"fields": "display_phone_number,verified_name"})
    except httpx.HTTPError as exc:
        raise WhatsAppError(f"network error: {exc.__class__.__name__}") from exc
    if resp.status_code >= 400:
        raise WhatsAppError(_error_text(resp))
    data = resp.json()
    return {"display_phone_number": data.get("display_phone_number"), "verified_name": data.get("verified_name")}


def within_service_window(last_customer_message_at: datetime | None, now: datetime | None = None) -> bool:
    if last_customer_message_at is None:
        return False
    now = now or datetime.now(timezone.utc)
    return now - last_customer_message_at < SERVICE_WINDOW


# --------------------------------------------------------------------------- templates

MAX_TEMPLATE_PAGES = 20


def list_templates(waba_id: str) -> list[dict]:
    """All templates of a WhatsApp Business Account (follows cursor pagination)."""
    if not is_configured():
        raise WhatsAppError("WhatsApp integration is not enabled on this server")
    fields = "id,name,language,status,category,components,parameter_format"
    out: list[dict] = []
    params: dict = {"fields": fields, "limit": 100}
    try:
        with _client() as c:
            for _ in range(MAX_TEMPLATE_PAGES):
                resp = c.get(f"/{waba_id}/message_templates", params=params)
                if resp.status_code >= 400:
                    raise WhatsAppError(_error_text(resp))
                body = resp.json()
                out.extend(x for x in body.get("data") or [] if isinstance(x, dict))
                after = ((body.get("paging") or {}).get("cursors") or {}).get("after")
                if not after or not (body.get("paging") or {}).get("next"):
                    break
                params = {"fields": fields, "limit": 100, "after": after}
    except httpx.HTTPError as exc:
        raise WhatsAppError(f"network error: {exc.__class__.__name__}") from exc
    return out


def send_template(phone_number_id: str, recipient_key: str, name: str, language: str, components: list[dict]) -> str:
    """Send an approved template. Returns the WhatsApp message id. Raises WhatsAppError."""
    if not is_configured():
        raise WhatsAppError("WhatsApp integration is not enabled on this server")
    template: dict = {"name": name, "language": {"code": language}}
    if components:
        template["components"] = components
    payload: dict = {"messaging_product": "whatsapp", "recipient_type": "individual", "type": "template", "template": template}
    if recipient_key.startswith(BSUID_PREFIX):
        payload["recipient"] = recipient_key[len(BSUID_PREFIX):]
    else:
        payload["to"] = recipient_key if recipient_key.startswith("+") else f"+{recipient_key}"
    try:
        with _client() as c:
            resp = c.post(f"/{phone_number_id}/messages", json=payload)
    except httpx.HTTPError as exc:
        raise WhatsAppError(f"network error: {exc.__class__.__name__}") from exc
    if resp.status_code >= 400:
        raise WhatsAppError(_error_text(resp))
    try:
        return str(resp.json()["messages"][0]["id"])
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise WhatsAppError("unexpected response from WhatsApp") from exc
