"""WhatsApp template messages. All Graph API calls go to a mock transport."""

from datetime import timedelta

import httpx
import pytest
from sqlalchemy import update

from app.core import ratelimit
from app.models import Message
from app.services import wa_templates
from app.services import whatsapp as wa
from tests.conftest import register
from tests.test_team import join
from tests.test_whatsapp import PNID, FakeGraph, connected, graph, payload, post_webhook  # noqa: F401  (fixtures)

WABA = "777000777"

TEMPLATES_PAGE_1 = [
    {"id": "t1", "name": "order_ready", "language": "en_US", "status": "APPROVED", "category": "UTILITY", "parameter_format": "POSITIONAL",
     "components": [
         {"type": "BODY", "text": "Hi {{1}}, your order {{2}} is ready for pickup.", "example": {"body_text": [["Amina", "A123"]]}},
         {"type": "FOOTER", "text": "Reply STOP to opt out"},
         {"type": "BUTTONS", "buttons": [{"type": "QUICK_REPLY", "text": "Thanks"}]}]},
    {"id": "t2", "name": "sale_named", "language": "en", "status": "APPROVED", "category": "MARKETING", "parameter_format": "NAMED",
     "components": [
         {"type": "HEADER", "format": "TEXT", "text": "Hello {{first_name}}", "example": {"header_text_named_params": [{"param_name": "first_name", "example": "Amina"}]}},
         {"type": "BODY", "text": "Our {{sale_name}} sale starts today.", "example": {"body_text_named_params": [{"param_name": "sale_name", "example": "Easter"}]}}]},
    {"id": "t3", "name": "with_image", "language": "en", "status": "APPROVED", "category": "MARKETING",
     "components": [{"type": "HEADER", "format": "IMAGE"}, {"type": "BODY", "text": "New arrivals!"}]},
]
TEMPLATES_PAGE_2 = [
    {"id": "t4", "name": "pending_one", "language": "en", "status": "PENDING", "category": "UTILITY", "components": [{"type": "BODY", "text": "Soon"}]},
    {"id": "t5", "name": "login_code", "language": "en", "status": "APPROVED", "category": "AUTHENTICATION",
     "components": [{"type": "BODY", "text": "{{1}} is your code"}, {"type": "BUTTONS", "buttons": [{"type": "OTP", "otp_type": "COPY_CODE"}]}]},
]


class TemplateGraph(FakeGraph):
    def __init__(self):
        super().__init__()
        self.pages = [TEMPLATES_PAGE_1, TEMPLATES_PAGE_2]

    def handler(self, request):
        if request.method == "GET" and request.url.path.endswith("/message_templates"):
            self.requests.append(request)
            assert request.url.path == f"/v27.0/{WABA}/message_templates"
            after = request.url.params.get("after")
            idx = int(after) if after else 0
            body = {"data": self.pages[idx]}
            if idx + 1 < len(self.pages):
                body["paging"] = {"cursors": {"after": str(idx + 1)}, "next": "https://graph.test/next"}
            return httpx.Response(200, json=body)
        return super().handler(request)


@pytest.fixture()
def tgraph(graph):  # noqa: F811
    g = TemplateGraph()
    wa.set_transport(httpx.MockTransport(g.handler))
    yield g


@pytest.fixture()
def synced(client, connected, tgraph):  # noqa: F811
    ch = connected["channel"]
    client.patch(f"{connected['base']}/channels/{ch['id']}", json={"business_account_id": WABA}, headers=connected["headers"])
    r = client.post(f"{connected['base']}/channels/{ch['id']}/templates/sync", headers=connected["headers"])
    assert r.status_code == 200, r.text
    templates = {t["name"]: t for t in client.get(f"{connected['base']}/channels/{ch['id']}/templates", headers=connected["headers"]).json()}
    return {**connected, "templates": templates, "sync": r.json()}


def start_conv(client, o):
    post_webhook(client, payload())
    return client.get(f"{o['base']}/conversations", headers=o["headers"]).json()[0]["id"]


def template_sends(g):
    return [s for s in g.sends if s.get("type") == "template"]


# --------------------------------------------------------------------------- analysis


def test_analyse_formats_and_unsupported_reasons():
    a = wa_templates.analyse({"components": [{"type": "BODY", "text": "{{2}} then {{1}} then {{2}}"}]})
    assert [p["key"] for p in a.parameters] == ["1", "2"] and a.supported
    named = wa_templates.analyse(TEMPLATES_PAGE_1[1])
    assert [(p["part"], p["key"], p["example"]) for p in named.parameters] == [("header", "first_name", "Amina"), ("body", "sale_name", "Easter")]
    assert wa_templates.analyse(TEMPLATES_PAGE_1[2]).reason == "Not supported yet: image header"
    url_var = wa_templates.analyse({"components": [{"type": "BODY", "text": "x"}, {"type": "BUTTONS", "buttons": [{"type": "URL", "url": "https://x.test/{{1}}"}]}]})
    assert not url_var.supported and "url button with a variable" in url_var.reason
    url_static = wa_templates.analyse({"components": [{"type": "BODY", "text": "x"}, {"type": "BUTTONS", "buttons": [{"type": "URL", "url": "https://x.test/"}]}]})
    assert url_static.supported
    assert "authentication" in wa_templates.analyse(TEMPLATES_PAGE_2[1] | {"category": "AUTHENTICATION"}).reason


# --------------------------------------------------------------------------- sync & listing


def test_sync_follows_pagination_and_marks_sendable(client, synced, tgraph):
    assert synced["sync"] == {"synced": 5, "removed": 0}
    t = synced["templates"]
    assert t["order_ready"]["sendable"] and t["sale_named"]["sendable"]
    assert not t["with_image"]["sendable"] and "image header" in t["with_image"]["not_sendable_reason"]
    assert not t["pending_one"]["sendable"] and "PENDING" in t["pending_one"]["not_sendable_reason"]
    assert not t["login_code"]["sendable"]
    assert t["order_ready"]["footer_text"] == "Reply STOP to opt out"

    tgraph.pages = [TEMPLATES_PAGE_1[:1]]  # two deleted on Meta's side
    r = client.post(f"{synced['base']}/channels/{synced['channel']['id']}/templates/sync", headers=synced["headers"]).json()
    assert r == {"synced": 1, "removed": 4}
    only = client.get(f"{synced['base']}/channels/{synced['channel']['id']}/templates", params={"sendable_only": True}, headers=synced["headers"]).json()
    assert [x["name"] for x in only] == ["order_ready"]


def test_sync_rules(client, connected, tgraph):  # noqa: F811
    ch = connected["channel"]
    url = f"{connected['base']}/channels/{ch['id']}/templates/sync"
    assert client.post(url, headers=connected["headers"]).status_code == 422  # no WABA id yet
    assert client.patch(f"{connected['base']}/channels/{ch['id']}", json={"business_account_id": "abc"}, headers=connected["headers"]).status_code == 422
    member_h, _ = join(client, connected, "m-tpl@example.com")
    client.patch(f"{connected['base']}/channels/{ch['id']}", json={"business_account_id": WABA}, headers=connected["headers"])
    assert client.post(url, headers=member_h).status_code == 403
    assert client.get(f"{connected['base']}/channels/{ch['id']}/templates", headers=member_h).status_code == 200
    sim = client.post(f"{connected['base']}/channels", json={"type": "whatsapp", "name": "sim"}, headers=connected["headers"]).json()
    assert client.get(f"{connected['base']}/channels/{sim['id']}/templates", headers=connected["headers"]).status_code == 422


# --------------------------------------------------------------------------- sending


def test_send_positional_template_outside_window(client, synced, tgraph, db):
    cid = start_conv(client, synced)
    s = db()
    s.execute(update(Message).where(Message.message_type == "incoming").values(created_at=Message.created_at - timedelta(hours=30)))
    s.commit()
    s.close()
    d = client.get(f"{synced['base']}/conversations/{cid}", headers=synced["headers"]).json()
    assert d["reply_window"]["applies"] and d["reply_window"]["open"] is False
    # Plain reply is refused locally...
    plain = client.post(f"{synced['base']}/conversations/{cid}/messages", json={"content": "hi"}, headers=synced["headers"]).json()
    assert plain["delivery_status"] == "failed"
    # ...but an approved template goes out
    t = synced["templates"]["order_ready"]
    r = client.post(f"{synced['base']}/conversations/{cid}/template",
                    json={"template_id": t["id"], "parameters": {"1": "Wanjiku", "2": "B-778"}}, headers=synced["headers"])
    assert r.status_code == 201, r.text
    msg = r.json()
    assert msg["delivery_status"] == "sent" and msg["meta"]["template"]["name"] == "order_ready"
    assert msg["content"] == "Hi Wanjiku, your order B-778 is ready for pickup.\n\nReply STOP to opt out"
    sent = template_sends(tgraph)[-1]
    assert sent["to"] == "+254711111111"
    assert sent["template"] == {"name": "order_ready", "language": {"code": "en_US"}, "components": [
        {"type": "body", "parameters": [{"type": "text", "text": "Wanjiku"}, {"type": "text", "text": "B-778"}]}]}


def test_send_named_template_with_header(client, synced, tgraph):
    cid = start_conv(client, synced)
    t = synced["templates"]["sale_named"]
    r = client.post(f"{synced['base']}/conversations/{cid}/template",
                    json={"template_id": t["id"], "parameters": {"first_name": "Wanjiku", "sale_name": "Christmas"}}, headers=synced["headers"]).json()
    assert r["content"] == "Hello Wanjiku\n\nOur Christmas sale starts today."
    comps = template_sends(tgraph)[-1]["template"]["components"]
    assert comps == [
        {"type": "header", "parameters": [{"type": "text", "text": "Wanjiku", "parameter_name": "first_name"}]},
        {"type": "body", "parameters": [{"type": "text", "text": "Christmas", "parameter_name": "sale_name"}]},
    ]


def test_send_validation(client, synced, tgraph):
    cid = start_conv(client, synced)
    url = f"{synced['base']}/conversations/{cid}/template"
    h = synced["headers"]
    t = synced["templates"]
    n = len(template_sends(tgraph))
    assert client.post(url, json={"template_id": t["order_ready"]["id"], "parameters": {"1": "x"}}, headers=h).status_code == 422
    assert client.post(url, json={"template_id": t["order_ready"]["id"], "parameters": {"1": "x", "2": " "}}, headers=h).status_code == 422
    assert client.post(url, json={"template_id": t["order_ready"]["id"], "parameters": {"1": "x", "2": "y", "9": "z"}}, headers=h).status_code == 422
    assert client.post(url, json={"template_id": t["pending_one"]["id"]}, headers=h).status_code == 422
    assert client.post(url, json={"template_id": t["with_image"]["id"]}, headers=h).status_code == 422
    assert len(template_sends(tgraph)) == n  # nothing sent for invalid requests
    # Template ids from another workspace are invisible
    h2, _ = register(client)
    ws2 = client.post("/api/workspaces", json={"name": "Other", "country": "KE"}, headers=h2).json()
    assert client.post(f"/api/workspaces/{ws2['id']}/conversations/{cid}/template", json={"template_id": t["order_ready"]["id"]}, headers=h2).status_code == 404
    # Not a WhatsApp conversation
    sim = client.post(f"{synced['base']}/conversations/simulate", json={"content": "hi"}, headers=h).json()["conversation"]["id"]
    assert client.post(f"{synced['base']}/conversations/{sim}/template", json={"template_id": t["order_ready"]["id"]}, headers=h).status_code == 422


def test_send_failure_recorded_and_rate_limited(client, synced, tgraph, monkeypatch):
    cid = start_conv(client, synced)
    url = f"{synced['base']}/conversations/{cid}/template"
    body = {"template_id": synced["templates"]["order_ready"]["id"], "parameters": {"1": "A", "2": "B"}}
    tgraph.fail_send = {"code": 132001, "message": "Template name does not exist in the translation"}
    r = client.post(url, json=body, headers=synced["headers"]).json()
    assert r["delivery_status"] == "failed" and "132001" in r["delivery_error"]
    tgraph.fail_send = None
    monkeypatch.setattr(ratelimit.template_sends, "max_events", 2)
    codes = [client.post(url, json=body, headers=synced["headers"]).status_code for _ in range(2)]
    assert codes == [201, 429]  # 1 earlier + 1 now = limit of 2


def test_start_conversation_requires_opt_in(client, synced, tgraph):
    url = f"{synced['base']}/channels/{synced['channel']['id']}/whatsapp/start"
    t = synced["templates"]["order_ready"]
    body = {"phone": "+254733000111", "contact_name": "Otieno", "template_id": t["id"], "parameters": {"1": "Otieno", "2": "C-1"}}
    assert client.post(url, json=body | {"opt_in_confirmed": False}, headers=synced["headers"]).status_code == 422
    assert client.post(url, json=body | {"opt_in_confirmed": True, "phone": "0733000111"}, headers=synced["headers"]).status_code == 422
    r = client.post(url, json=body | {"opt_in_confirmed": True}, headers=synced["headers"])
    assert r.status_code == 201, r.text
    conv = r.json()
    assert conv["contact"]["name"] == "Otieno" and conv["handled_by"] == "human"
    assert any("opted in" in m["content"] for m in conv["messages"])
    assert template_sends(tgraph)[-1]["to"] == "+254733000111"
    # Customer replies -> same conversation, AI-free (team owns it)
    post_webhook(client, payload(text="Great, thanks", sender="254733000111", name="Otieno", msg_id="wamid.R1"))
    convs = client.get(f"{synced['base']}/conversations", headers=synced["headers"]).json()
    assert len([c for c in convs if c["contact"]["name"] == "Otieno"]) == 1
    # Starting again reuses contact + conversation
    r2 = client.post(url, json=body | {"opt_in_confirmed": True}, headers=synced["headers"]).json()
    assert r2["id"] == conv["id"]


def test_template_status_webhook(client, synced, tgraph):
    tid = synced["templates"]["order_ready"]["id"]
    body = {"object": "whatsapp_business_account", "entry": [{"id": WABA, "changes": [{"field": "message_template_status_update", "value": {
        "event": "PAUSED", "message_template_id": "t1", "message_template_name": "order_ready", "message_template_language": "en-US", "reason": "NONE"}}]}]}
    r = post_webhook(client, body)
    assert r.json()["outcomes"] == {"template_updated": 1}
    t = {x["id"]: x for x in client.get(f"{synced['base']}/channels/{synced['channel']['id']}/templates", headers=synced["headers"]).json()}[tid]
    assert t["status"] == "PAUSED" and not t["sendable"]
    notes = client.get(f"{synced['base']}/notifications", headers=synced["headers"]).json()
    assert notes[0]["type"] == "template_status" and "order_ready" in notes[0]["title"]
    body["entry"][0]["changes"][0]["value"]["message_template_id"] = "nope"
    assert post_webhook(client, body).json()["outcomes"] == {"template_unknown": 1}


def test_reply_window_flags(client, synced, tgraph):
    cid = start_conv(client, synced)
    d = client.get(f"{synced['base']}/conversations/{cid}", headers=synced["headers"]).json()
    assert d["reply_window"]["applies"] and d["reply_window"]["open"] and d["reply_window"]["expires_at"]
    sim = client.post(f"{synced['base']}/conversations/simulate", json={"content": "hi"}, headers=synced["headers"]).json()
    assert sim["conversation"]["reply_window"] == {"applies": False, "open": True, "expires_at": None}
