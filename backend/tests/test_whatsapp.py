"""WhatsApp Cloud API adapter. All Graph API calls go to a mock transport; nothing leaves the machine."""

import hashlib
import hmac
import json
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import update

from app.core.config import settings
from app.models import Message
from app.services import whatsapp as wa
from tests.conftest import add_product, register
from tests.test_team import join

PNID = "1234567890"
SECRET = "test-app-secret"


class FakeGraph:
    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.fail_send: dict | None = None
        self.lookup_status = 200
        self.counter = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.headers["Authorization"] == "Bearer test-token"
        assert request.url.path.startswith("/v27.0/")
        if request.method == "GET":
            if self.lookup_status != 200:
                return httpx.Response(self.lookup_status, json={"error": {"code": 100, "message": "Unsupported get request"}})
            return httpx.Response(200, json={"display_phone_number": "+254 700 000000", "verified_name": "Nairobi Threads", "id": PNID})
        if self.fail_send:
            return httpx.Response(400, json={"error": self.fail_send})
        self.counter += 1
        return httpx.Response(200, json={"messaging_product": "whatsapp", "messages": [{"id": f"wamid.OUT{self.counter}"}]})

    @property
    def sends(self):
        return [json.loads(r.content) for r in self.requests if r.method == "POST"]


@pytest.fixture()
def graph(monkeypatch):
    g = FakeGraph()
    for k, v in {
        "WHATSAPP_ENABLED": True,
        "WHATSAPP_ACCESS_TOKEN": "test-token",
        "WHATSAPP_APP_SECRET": SECRET,
        "WHATSAPP_VERIFY_TOKEN": "verify-me",
        "WHATSAPP_PHONE_NUMBER_IDS": f"{PNID},999999",
        "WHATSAPP_API_BASE": "https://graph.test",
    }.items():
        monkeypatch.setattr(settings, k, v)
    wa.set_transport(httpx.MockTransport(g.handler))
    yield g
    wa.set_transport(None)


@pytest.fixture()
def connected(client, owner, graph):
    add_product(client, owner, "Black Jeans", 1500, [("Black", "28", 3)], category="Jeans", tags=["jeans"])
    r = client.post(f"{owner['base']}/channels", json={"type": "whatsapp", "name": "Shop WhatsApp", "phone_number_id": PNID}, headers=owner["headers"])
    assert r.status_code == 201, r.text
    return {**owner, "channel": r.json()}


def payload(text="Do you have black jeans in size 28?", msg_id="wamid.IN1", sender="254711111111", name="Wanjiku", mtype="text", bsuid=None, pnid=PNID):
    msg = {"id": msg_id, "timestamp": "1795000000", "type": mtype}
    if sender:
        msg["from"] = sender
    if bsuid:
        msg["from_user_id"] = bsuid
    if mtype == "text":
        msg["text"] = {"body": text}
    elif mtype == "image":
        msg["image"] = {"id": "media1", "mime_type": "image/jpeg"}
    contact = {"profile": {"name": name}}
    if sender:
        contact["wa_id"] = sender
    if bsuid:
        contact["user_id"] = bsuid
    return {"object": "whatsapp_business_account", "entry": [{"id": "WABA", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp", "metadata": {"display_phone_number": "254700000000", "phone_number_id": pnid},
        "contacts": [contact], "messages": [msg]}}]}]}


def status_payload(wamid, status, errors=None):
    st = {"id": wamid, "status": status, "timestamp": "1795000100", "recipient_id": "254711111111"}
    if errors:
        st["errors"] = errors
    return {"object": "whatsapp_business_account", "entry": [{"id": "WABA", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp", "metadata": {"display_phone_number": "254700000000", "phone_number_id": PNID},
        "statuses": [st]}}]}]}


def post_webhook(client, body: dict, secret=SECRET, signature=None):
    raw = json.dumps(body).encode()
    sig = signature or "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return client.post("/api/webhooks/whatsapp", content=raw, headers={"X-Hub-Signature-256": sig, "Content-Type": "application/json"})


def inbox(client, o):
    return client.get(f"{o['base']}/conversations", headers=o["headers"]).json()


def detail(client, o, cid):
    return client.get(f"{o['base']}/conversations/{cid}", headers=o["headers"]).json()


# --------------------------------------------------------------------------- disabled / setup


def test_everything_off_by_default(client, owner):
    assert settings.WHATSAPP_ENABLED is False
    assert client.get("/api/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "x", "hub.challenge": "1"}).status_code == 404
    assert client.post("/api/webhooks/whatsapp", content=b"{}").status_code == 404
    r = client.post(f"{owner['base']}/channels", json={"type": "whatsapp", "name": "WA", "phone_number_id": PNID}, headers=owner["headers"])
    assert r.status_code == 409
    # Without a phone_number_id it's still the simulated channel
    sim = client.post(f"{owner['base']}/channels", json={"type": "whatsapp", "name": "WA sim"}, headers=owner["headers"]).json()
    assert sim["is_mock"] is True
    st = client.get("/api/integrations", headers=owner["headers"]).json()["whatsapp"]
    assert st["enabled"] is False and st["configured"] is False and "secret" not in json.dumps(st).lower()


def test_webhook_verification(client, graph):
    ok = client.get("/api/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "12345"})
    assert ok.status_code == 200 and ok.text == "12345"
    bad = client.get("/api/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "12345"})
    assert bad.status_code == 403


def test_connect_rules(client, owner, graph):
    base, h = owner["base"], owner["headers"]
    r = client.post(f"{base}/channels", json={"type": "whatsapp", "name": "WA", "phone_number_id": "555555"}, headers=h)
    assert r.status_code == 403  # not allow-listed
    assert client.post(f"{base}/channels", json={"type": "whatsapp", "name": "WA", "phone_number_id": "12ab"}, headers=h).status_code == 422
    graph.lookup_status = 400
    assert client.post(f"{base}/channels", json={"type": "whatsapp", "name": "WA", "phone_number_id": PNID}, headers=h).status_code == 422
    graph.lookup_status = 200
    ch = client.post(f"{base}/channels", json={"type": "whatsapp", "name": "WA", "phone_number_id": PNID}, headers=h).json()
    assert ch["is_mock"] is False and ch["external_id"] == PNID and ch["display_phone_number"] == "+254 700 000000"
    # Same number can't be claimed again, by anyone
    h2, _ = register(client)
    ws2 = client.post("/api/workspaces", json={"name": "Other", "country": "KE"}, headers=h2).json()
    r = client.post(f"/api/workspaces/{ws2['id']}/channels", json={"type": "whatsapp", "name": "WA", "phone_number_id": PNID}, headers=h2)
    assert r.status_code == 409
    member_h, _ = join(client, owner, "m-wa@example.com")
    assert client.post(f"{base}/channels", json={"type": "whatsapp", "name": "WA", "phone_number_id": "999999"}, headers=member_h).status_code == 403


# --------------------------------------------------------------------------- inbound


def test_inbound_text_gets_grounded_ai_reply_sent_to_whatsapp(client, connected, graph):
    r = post_webhook(client, payload())
    assert r.status_code == 200 and r.json()["outcomes"] == {"replied": 1}
    sent = graph.sends[-1]
    assert sent["to"] == "+254711111111" and sent["type"] == "text" and sent["messaging_product"] == "whatsapp"
    assert "KSh 1,500" in sent["text"]["body"]

    conv = inbox(client, connected)[0]
    assert conv["channel"]["type"] == "whatsapp" and conv["contact"]["name"] == "Wanjiku"
    msgs = detail(client, connected, conv["id"])["messages"]
    ai = [m for m in msgs if m["sender_type"] == "ai"][0]
    assert ai["delivery_status"] == "sent"


def test_bad_signature_rejected_and_nothing_stored(client, connected, graph):
    assert post_webhook(client, payload(), signature="sha256=deadbeef").status_code == 401
    assert post_webhook(client, payload(), secret="wrong-secret").status_code == 401
    raw = json.dumps(payload()).encode()
    assert client.post("/api/webhooks/whatsapp", content=raw).status_code == 401  # no header
    assert inbox(client, connected) == [] and graph.sends == []


def test_retries_are_deduplicated_and_conversation_reused(client, connected, graph):
    post_webhook(client, payload())
    r = post_webhook(client, payload())  # Meta retry, same wamid
    assert r.json()["outcomes"] == {"duplicate": 1}
    post_webhook(client, payload(text="thanks!", msg_id="wamid.IN2"))
    convs = inbox(client, connected)
    assert len(convs) == 1
    msgs = detail(client, connected, convs[0]["id"])["messages"]
    assert [m["content"] for m in msgs if m["sender_type"] == "contact"] == ["Do you have black jeans in size 28?", "thanks!"]
    assert len(graph.sends) == 2


def test_status_updates_progress_and_failures_notify(client, connected, graph):
    post_webhook(client, payload())
    cid = inbox(client, connected)[0]["id"]
    ai_id = lambda: [m for m in detail(client, connected, cid)["messages"] if m["sender_type"] == "ai"][0]  # noqa: E731
    post_webhook(client, status_payload("wamid.OUT1", "delivered"))
    assert ai_id()["delivery_status"] == "delivered"
    post_webhook(client, status_payload("wamid.OUT1", "read"))
    post_webhook(client, status_payload("wamid.OUT1", "delivered"))  # late, out of order
    assert ai_id()["delivery_status"] == "read"
    post_webhook(client, status_payload("wamid.OUT1", "failed", [{"code": 131026, "title": "Message undeliverable"}]))
    m = ai_id()
    assert m["delivery_status"] == "failed" and "131026" in m["delivery_error"]
    notes = client.get(f"{connected['base']}/notifications", headers=connected["headers"]).json()
    assert notes[0]["type"] == "delivery_failed"
    assert post_webhook(client, status_payload("wamid.UNKNOWN", "read")).json()["outcomes"] == {"status_unknown_message": 1}


def test_non_text_message_goes_to_human(client, connected, graph):
    r = post_webhook(client, payload(mtype="image", msg_id="wamid.IMG"))
    assert r.json()["outcomes"] == {"stored": 1} and graph.sends == []
    conv = inbox(client, connected)[0]
    assert conv["needs_human"] is True and "image" in conv["handover_reason"]


def test_bsuid_sender_addressed_by_recipient(client, connected, graph):
    post_webhook(client, payload(sender=None, bsuid="US.13491208655302741918", name="Kamau"))
    sent = graph.sends[-1]
    assert sent["recipient"] == "US.13491208655302741918" and "to" not in sent
    assert inbox(client, connected)[0]["contact"]["name"] == "Kamau"


def test_unknown_number_ignored(client, connected, graph):
    r = post_webhook(client, payload(pnid="999999"))  # allow-listed but not connected
    assert r.status_code == 200 and r.json()["outcomes"] == {"unknown_number": 1}
    assert inbox(client, connected) == []


def test_disconnected_channel_stores_message_without_replying(client, connected, graph):
    client.patch(f"{connected['base']}/channels/{connected['channel']['id']}", json={"status": "disconnected"}, headers=connected["headers"])
    r = post_webhook(client, payload())
    assert r.json()["outcomes"] == {"stored": 1} and graph.sends == []
    conv = inbox(client, connected)[0]
    assert conv["needs_human"] and "disconnected" in conv["handover_reason"]


def test_malformed_payloads_are_harmless(client, connected, graph):
    for body in ({}, {"object": "page"}, {"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages", "value": {}}]}]},
                 {"object": "whatsapp_business_account", "entry": [None]}):
        assert post_webhook(client, body).status_code == 200
    raw = b"not json"
    sig = "sha256=" + hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
    assert client.post("/api/webhooks/whatsapp", content=raw, headers={"X-Hub-Signature-256": sig}).status_code == 400


# --------------------------------------------------------------------------- outbound from the team


def test_agent_reply_delivered_and_24h_window_enforced(client, connected, graph, db):
    post_webhook(client, payload())
    cid = inbox(client, connected)[0]["id"]
    r = client.post(f"{connected['base']}/conversations/{cid}/messages", json={"content": "Hi Wanjiku, Jane here"}, headers=connected["headers"]).json()
    assert r["delivery_status"] == "sent" and graph.sends[-1]["text"]["body"] == "Hi Wanjiku, Jane here"

    # Private notes never go to WhatsApp
    n = len(graph.sends)
    client.post(f"{connected['base']}/conversations/{cid}/messages", json={"content": "note", "is_private": True}, headers=connected["headers"])
    assert len(graph.sends) == n

    # Customer's last message 25 h ago -> refused locally, no API call
    s = db()
    s.execute(update(Message).where(Message.message_type == "incoming").values(created_at=Message.created_at - timedelta(hours=25)))
    s.commit()
    s.close()
    r = client.post(f"{connected['base']}/conversations/{cid}/messages", json={"content": "Still there?"}, headers=connected["headers"]).json()
    assert r["delivery_status"] == "failed" and "24-hour" in r["delivery_error"] and len(graph.sends) == n


def test_api_error_is_recorded(client, connected, graph):
    post_webhook(client, payload())
    cid = inbox(client, connected)[0]["id"]
    graph.fail_send = {"code": 131047, "message": "Re-engagement message"}
    r = client.post(f"{connected['base']}/conversations/{cid}/messages", json={"content": "hello"}, headers=connected["headers"]).json()
    assert r["delivery_status"] == "failed" and r["delivery_error"].startswith("131047")


def test_simulator_refuses_real_whatsapp_channel(client, connected, graph):
    r = client.post(f"{connected['base']}/conversations/simulate", json={"content": "hi", "channel_id": connected["channel"]["id"]}, headers=connected["headers"])
    assert r.status_code == 422
