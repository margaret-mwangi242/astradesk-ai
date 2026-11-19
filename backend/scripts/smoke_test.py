"""End-to-end smoke test of milestone 1 against running servers.

Usage:  python scripts/smoke_test.py [base_url]
Default base_url is the Vite dev server (http://127.0.0.1:5173), which proxies
/api to the backend - so this also verifies frontend/backend integration.
Creates a uniquely named fictional account and workspace, then deletes the workspace.
"""

import sys
import uuid

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
c = httpx.Client(base_url=BASE, timeout=30)


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        sys.exit(1)


html = c.get("/")
check(html.status_code == 200 and "<div id=\"root\">" in html.text, "frontend serves index.html")

email = f"smoke-{uuid.uuid4().hex[:8]}@example.com"
r = c.post("/api/auth/register", json={"full_name": "Smoke Tester", "email": email, "password": "smoke-test-password-1"})
check(r.status_code == 201, "register via proxy")
h = {"Authorization": f"Bearer {r.json()['access_token']}"}

ws = c.post("/api/workspaces", json={"name": "Smoke Boutique", "country": "KE", "currency": "KES"}, headers=h).json()
base = f"/api/workspaces/{ws['id']}"
check(ws.get("role") == "owner", "create workspace")

imported = c.post(f"{base}/products/mock-import", headers=h).json()
check(len(imported) == 4 and all(p["status"] == "draft" for p in imported), "mock catalogue import -> drafts")
for p in imported:
    check(c.post(f"{base}/products/{p['id']}/approve", headers=h).status_code == 200, f"approve {p['name']}")

a = c.patch(f"{base}/assistant", json={"tone": "friendly", "business_policies": "We deliver within Nairobi in 24 hours."}, headers=h)
check(a.status_code == 200, "configure assistant")

r = c.post(f"{base}/conversations/simulate", json={"content": "Do you have black jeans in size 28?", "contact_name": "Wanjiru"}, headers=h).json()
reply = r["ai_reply"]["content"]
print("     AI:", reply)
check("KSh 1,500" in reply and "28" in reply, "AI answers in-stock question with price")
cid = r["conversation"]["id"]

r = c.post(f"{base}/conversations/{cid}/simulate", json={"content": "And the floral summer dress in size M?"}, headers=h).json()
print("     AI:", r["ai_reply"]["content"])
check("out of stock" in r["ai_reply"]["content"] and "Wrap Midi Dress" in r["ai_reply"]["content"], "AI recommends verified alternative")

r = c.post(f"{base}/conversations/{cid}/simulate", json={"content": "Can I talk to a human?"}, headers=h).json()
check(r["conversation"]["needs_human"], "handover to human")
inbox = c.get(f"{base}/conversations?view=needs_human", headers=h).json()
check(any(x["id"] == cid for x in inbox), "unified inbox shows conversation needing human")
check(c.post(f"{base}/conversations/{cid}/messages", json={"content": "Hi Wanjiru, happy to help!"}, headers=h).status_code == 201, "agent replies")
check(c.patch(f"{base}/conversations/{cid}", json={"status": "resolved"}, headers=h).json()["status"] == "resolved", "resolve")

ins = c.get(f"{base}/insights", headers=h).json()
check(ins["conversations"]["total"] == 1 and ins["out_of_stock_demand"], "insights populated")

check(c.delete(base, headers=h).status_code == 204, "cleanup workspace")
print("ALL SMOKE CHECKS PASSED")
