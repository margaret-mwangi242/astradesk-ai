"""WhatsApp message templates: analysis, sync, rendering and status updates.

Meta facts used (checked 2026-11-19): list via GET /{WABA}/message_templates; only APPROVED templates can be
sent; placeholders are positional {{1}} or named {{first_name}} (named params are sent with "parameter_name");
header text allows at most 1 parameter; status changes arrive on the `message_template_status_update` webhook.

Deliberately supported subset: TEXT header (<= 1 variable), BODY, FOOTER, and buttons WITHOUT variables.
Anything else is synced and shown, but marked unsupported with a reason.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Channel, Notification, WhatsAppTemplate
from app.models._common import utcnow
from app.services import whatsapp as wa

PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")
MAX_PARAM_LEN = 1024
BAD_STATUSES = {"PAUSED", "DISABLED", "REJECTED", "FLAGGED", "LOCKED", "LIMIT_EXCEEDED", "ARCHIVED", "DELETED", "PENDING_DELETION"}


class TemplateError(ValueError):
    pass


@dataclass
class Analysis:
    header_text: str | None
    body_text: str
    footer_text: str | None
    parameters: list[dict]
    supported: bool
    reason: str | None


def _keys(text: str, fmt: str) -> list[str]:
    found: list[str] = []
    for k in PLACEHOLDER.findall(text or ""):
        if k not in found:
            found.append(k)
    if fmt == "POSITIONAL":
        found.sort(key=lambda k: int(k) if k.isdigit() else 10**6)
    return found


def _examples(component: dict, part: str, keys: list[str]) -> dict[str, str]:
    ex = component.get("example") or {}
    out: dict[str, str] = {}
    if part == "body":
        for item in ex.get("body_text_named_params") or []:
            out[str(item.get("param_name"))] = str(item.get("example", ""))
        rows = ex.get("body_text") or []
        if rows and isinstance(rows[0], list):
            for k, v in zip(keys, rows[0]):
                out.setdefault(k, str(v))
    else:
        for item in ex.get("header_text_named_params") or []:
            out[str(item.get("param_name"))] = str(item.get("example", ""))
        for k, v in zip(keys, ex.get("header_text") or []):
            out.setdefault(k, str(v))
    return out


def analyse(raw: dict) -> Analysis:
    fmt = str(raw.get("parameter_format") or "POSITIONAL").upper()
    header = body = footer = None
    params: list[dict] = []
    problems: list[str] = []
    for comp in raw.get("components") or []:
        if not isinstance(comp, dict):
            continue
        ctype = str(comp.get("type", "")).upper()
        if ctype == "HEADER":
            hfmt = str(comp.get("format", "")).upper()
            if hfmt != "TEXT":
                problems.append(f"{hfmt.lower() or 'media'} header")
                continue
            header = comp.get("text") or ""
            keys = _keys(header, fmt)
            if len(keys) > 1:
                problems.append("header with more than one variable")
            ex = _examples(comp, "header", keys)
            params += [{"part": "header", "key": k, "example": ex.get(k, "")} for k in keys]
        elif ctype == "BODY":
            body = comp.get("text") or ""
            keys = _keys(body, fmt)
            ex = _examples(comp, "body", keys)
            params += [{"part": "body", "key": k, "example": ex.get(k, "")} for k in keys]
        elif ctype == "FOOTER":
            footer = comp.get("text") or None
        elif ctype == "BUTTONS":
            for b in comp.get("buttons") or []:
                btype = str((b or {}).get("type", "")).upper()
                if btype in ("QUICK_REPLY", "PHONE_NUMBER"):
                    continue
                if btype == "URL" and not PLACEHOLDER.search(str(b.get("url", ""))):
                    continue
                problems.append(f"{btype.lower().replace('_', ' ') or 'unknown'} button" + (" with a variable" if btype == "URL" else ""))
        else:
            problems.append(f"{ctype.lower().replace('_', ' ')} component")
    category = str(raw.get("category", "")).upper()
    if category == "AUTHENTICATION":
        problems.append("authentication (one-time code) templates")
    if body is None:
        problems.append("no body text")
    reason = ("Not supported yet: " + ", ".join(dict.fromkeys(problems))) if problems else None
    return Analysis(header, body or "", footer, params, not problems, reason)


def sync_channel(db: Session, channel: Channel) -> dict:
    """Replace the local copy of this channel's templates with Meta's. Caller commits."""
    waba = (channel.config or {}).get("waba_id")
    if not waba:
        raise TemplateError("Add the WhatsApp Business Account ID to this channel first")
    remote = wa.list_templates(waba)
    existing = {(t.name, t.language): t for t in db.scalars(select(WhatsAppTemplate).where(WhatsAppTemplate.channel_id == channel.id))}
    seen = set()
    now = utcnow()
    for raw in remote:
        name, lang = str(raw.get("name") or ""), str(raw.get("language") or "")
        if not name or not lang or (name, lang) in seen:
            continue
        seen.add((name, lang))
        a = analyse(raw)
        t = existing.get((name, lang)) or WhatsAppTemplate(workspace_id=channel.workspace_id, channel_id=channel.id, name=name[:512], language=lang[:20])
        t.external_id = str(raw.get("id") or "")[:64]
        t.category = str(raw.get("category") or "")[:30]
        t.status = str(raw.get("status") or "")[:30]
        t.parameter_format = str(raw.get("parameter_format") or "POSITIONAL").upper()[:20]
        t.components = raw.get("components") or []
        t.header_text, t.body_text, t.footer_text = a.header_text, a.body_text, a.footer_text
        t.parameters, t.supported, t.unsupported_reason = a.parameters, a.supported, a.reason
        t.synced_at = now
        db.add(t)
    removed = 0
    for key, t in existing.items():
        if key not in seen:
            db.delete(t)
            removed += 1
    return {"synced": len(seen), "removed": removed}


def is_sendable(t: WhatsAppTemplate) -> tuple[bool, str | None]:
    if t.status != "APPROVED":
        return False, f"Template status is {t.status}; only APPROVED templates can be sent"
    if not t.supported:
        return False, t.unsupported_reason
    return True, None


def render(t: WhatsAppTemplate, values: dict[str, str]) -> tuple[str, list[dict]]:
    """Validate values; return (text for the inbox, Graph API components)."""
    clean: dict[tuple[str, str], str] = {}
    for p in t.parameters:
        v = str(values.get(p["key"], "")).strip()
        if not v:
            raise TemplateError(f"Fill in {{{{{p['key']}}}}}")
        if len(v) > MAX_PARAM_LEN:
            raise TemplateError(f"{{{{{p['key']}}}}} is too long")
        clean[(p["part"], p["key"])] = v
    unknown = set(values) - {p["key"] for p in t.parameters}
    if unknown:
        raise TemplateError(f"Unknown parameter(s): {', '.join(sorted(unknown))}")

    def fill(text: str | None, part: str) -> str | None:
        if text is None:
            return None
        return PLACEHOLDER.sub(lambda m: clean.get((part, m.group(1)), m.group(0)), text)

    named = t.parameter_format == "NAMED"
    components = []
    for part in ("header", "body"):
        ps = [p for p in t.parameters if p["part"] == part]
        if ps:
            params = []
            for p in ps:
                item = {"type": "text", "text": clean[(part, p["key"])]}
                if named:
                    item["parameter_name"] = p["key"]
                params.append(item)
            components.append({"type": part, "parameters": params})
    lines = [x for x in (fill(t.header_text, "header"), fill(t.body_text, "body"), t.footer_text) if x]
    return "\n\n".join(lines), components


def apply_status_update(db: Session, value: dict) -> int:
    """Handle a message_template_status_update webhook value. Returns rows updated. Caller commits."""
    tid = str(value.get("message_template_id") or "")
    event = str(value.get("event") or "").upper()
    if not tid or not event:
        return 0
    rows = db.scalars(select(WhatsAppTemplate).where(WhatsAppTemplate.external_id == tid)).all()
    for t in rows:
        previous, t.status = t.status, event[:30]
        if event in BAD_STATUSES and previous == "APPROVED":
            reason = value.get("reason")
            db.add(
                Notification(
                    workspace_id=t.workspace_id,
                    type="template_status",
                    title=f"WhatsApp template '{t.name}' is now {event.lower().replace('_', ' ')}",
                    body=f"Reason: {reason}" if reason and reason != "NONE" else "It can't be sent until Meta approves it again.",
                )
            )
    return len(rows)
