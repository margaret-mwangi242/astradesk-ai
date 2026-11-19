"""Cross-process WhatsApp check against a running backend and a local FAKE Graph API.

Nothing is sent to Meta. Start the backend with test-only settings, e.g. (PowerShell):

    $env:WHATSAPP_ENABLED="true"; $env:WHATSAPP_ACCESS_TOKEN="e2e-token"; $env:WHATSAPP_APP_SECRET="e2e-secret"
    $env:WHATSAPP_VERIFY_TOKEN="e2e-verify"; $env:WHATSAPP_PHONE_NUMBER_IDS="1111122222"
    $env:WHATSAPP_API_BASE="http://127.0.0.1:8765"; $env:SCHEDULER_ENABLED="false"
    .venv-win\\Scripts\\python -m uvicorn app.main:app --port 8000

then run:  python scripts/whatsapp_e2e.py
"""

import hashlib
import hmac
import json
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

API = "http://127.0.0.1:8000"
PNID, SECRET, TOKEN, WABA = "1111122222", "e2e-secret", "e2e-token", "3333344444"
TEMPLATES = {"data": [{"id": "9001", "name": "order_ready", "language": "en_US", "status": "APPROVED", "category": "UTILITY",
                       "parameter_format": "POSITIONAL",
                       "components": [{"type": "BODY", "text": "Hi {{1}}, your order {{2}} is ready.",
                                       "example": {"body_text": [["Amina", "A1"]]}}]}]}
received: list[dict] = []


class FakeGraph(BaseHTTPRequestHandler):
    def _reply(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # phone number lookup / template list
        if self.path.startswith(f"/v27.0/{WABA}/message_templates"):
            ok = self.headers.get("Authorization") == f"Bearer {TOKEN}"
            return self._reply(200 if ok else 401, TEMPLATES if ok else {"error": {"code": 190, "message": "bad token"}})
        ok = self.headers.get("Authorization") == f"Bearer {TOKEN}" and self.path.startswith(f"/v27.0/{PNID}")
        self._reply(200 if ok else 401, {"display_phone_number": "+254 700 111 222", "verified_name": "E2E Shop", "id": PNID}
                    if ok else {"error": {"code": 190, "message": "bad token"}})

    def do_POST(self):  # send message
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        received.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
        self._reply(200, {"messaging_product": "whatsapp", "messages": [{"id": f"wamid.E2E{len(received)}"}]})

    def log_message(self, *args):
        pass


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        sys.exit(1)


def signed_post(c, body):
    raw = json.dumps(body).encode()
    sig = "sha256=" + hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
    return c.post("/api/webhooks/whatsapp", content=raw, headers={"X-Hub-Signature-256": sig, "Content-Type": "application/json"})


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 8765), FakeGraph)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    c = httpx.Client(base_url=API, timeout=30)
    for _ in range(50):
        try:
            if c.get("/health").status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.2)

    v = c.get("/api/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "e2e-verify", "hub.challenge": "777"})
    check(v.status_code == 200 and v.text == "777", "Meta-style webhook verification handshake")

    email = f"wa-e2e-{uuid.uuid4().hex[:8]}@example.com"
    h = {"Authorization": "Bearer " + c.post("/api/auth/register", json={"full_name": "WA E2E", "email": email, "password": "wa-e2e-password-1"}).json()["access_token"]}
    ws = c.post("/api/workspaces", json={"name": "WA E2E Shop", "country": "KE", "currency": "KES"}, headers=h).json()
    base = f"/api/workspaces/{ws['id']}"
    try:
        c.post(f"{base}/products", json={"name": "Red Dress", "price": "2200", "status": "approved", "category": "Dresses",
                                         "variants": [{"color": "Red", "size": "M", "stock_quantity": 2}]}, headers=h)
        ch = c.post(f"{base}/channels", json={"type": "whatsapp", "name": "Shop WA", "phone_number_id": PNID}, headers=h)
        check(ch.status_code == 201 and ch.json()["display_phone_number"] == "+254 700 111 222", "connect WhatsApp number (lookup via fake Graph)")

        msg = {"object": "whatsapp_business_account", "entry": [{"id": "W", "changes": [{"field": "messages", "value": {
            "messaging_product": "whatsapp", "metadata": {"display_phone_number": "254700111222", "phone_number_id": PNID},
            "contacts": [{"profile": {"name": "Akinyi"}, "wa_id": "254722333444"}],
            "messages": [{"from": "254722333444", "id": f"wamid.IN.{uuid.uuid4().hex}", "timestamp": str(int(time.time())),
                          "type": "text", "text": {"body": "Do you have the red dress in size M?"}}]}}]}]}
        r = signed_post(c, msg)
        check(r.status_code == 200 and r.json()["outcomes"] == {"replied": 1}, "signed inbound webhook processed")
        check(received and received[-1]["body"]["to"] == "+254722333444" and "KSh 2,200" in received[-1]["body"]["text"]["body"]
              and received[-1]["auth"] == f"Bearer {TOKEN}" and received[-1]["path"] == f"/v27.0/{PNID}/messages",
              "AI reply sent to the customer through the Graph API")
        print("     Sent:", received[-1]["body"]["text"]["body"])
        check(signed_post(c, msg).json()["outcomes"] == {"duplicate": 1} and len(received) == 1, "Meta retry deduplicated")

        conv = c.get(f"{base}/conversations", headers=h).json()[0]
        check(conv["channel"]["type"] == "whatsapp" and conv["contact"]["name"] == "Akinyi", "conversation in the dashboard inbox")
        out = c.post(f"{base}/conversations/{conv['id']}/messages", json={"content": "Hi Akinyi, it's Jane"}, headers=h).json()
        check(out["delivery_status"] == "sent" and received[-1]["body"]["text"]["body"] == "Hi Akinyi, it's Jane", "team reply delivered")

        st = {"object": "whatsapp_business_account", "entry": [{"id": "W", "changes": [{"field": "messages", "value": {
            "messaging_product": "whatsapp", "metadata": {"display_phone_number": "254700111222", "phone_number_id": PNID},
            "statuses": [{"id": f"wamid.E2E{len(received)}", "status": "read", "timestamp": str(int(time.time())), "recipient_id": "254722333444"}]}}]}]}
        signed_post(c, st)
        msgs = c.get(f"{base}/conversations/{conv['id']}", headers=h).json()["messages"]
        check([m for m in msgs if m["sender_type"] == "agent"][-1]["delivery_status"] == "read", "read receipt applied")
        # --- templates
        c.patch(f"{base}/channels/{ch.json()['id']}", json={"business_account_id": WABA}, headers=h)
        sy = c.post(f"{base}/channels/{ch.json()['id']}/templates/sync", headers=h).json()
        check(sy == {"synced": 1, "removed": 0}, "templates synced from the (fake) Graph API")
        tpl = c.get(f"{base}/channels/{ch.json()['id']}/templates", headers=h).json()[0]
        tm = c.post(f"{base}/conversations/{conv['id']}/template", json={"template_id": tpl["id"], "parameters": {"1": "Akinyi", "2": "R-55"}}, headers=h).json()
        sent = received[-1]["body"]
        check(tm["delivery_status"] == "sent" and sent["type"] == "template" and sent["template"]["name"] == "order_ready"
              and sent["template"]["components"][0]["parameters"][1]["text"] == "R-55", "template sent in a conversation")
        st2 = c.post(f"{base}/channels/{ch.json()['id']}/whatsapp/start", json={"phone": "+254799888777", "contact_name": "Baraka",
                     "template_id": tpl["id"], "parameters": {"1": "Baraka", "2": "R-56"}, "opt_in_confirmed": True}, headers=h)
        check(st2.status_code == 201 and received[-1]["body"]["to"] == "+254799888777", "business-initiated conversation with a template")
        check(signed_post(c, {"object": "x"}).status_code == 200 and c.post("/api/webhooks/whatsapp", content=b"{}").status_code == 401,
              "unsigned webhook rejected")
    finally:
        c.delete(base, headers=h)
        server.shutdown()
    print("ALL WHATSAPP E2E CHECKS PASSED")


if __name__ == "__main__":
    main()
