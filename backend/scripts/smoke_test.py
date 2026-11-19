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
BACKEND = (sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8000").rstrip("/")
c = httpx.Client(base_url=BASE, timeout=30)
visitor = httpx.Client(base_url=BACKEND, timeout=30)  # website visitors talk to the backend origin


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

# --- Website widget ---------------------------------------------------------
ch = c.post(f"{base}/channels", json={"type": "website", "name": "Smoke site"}, headers=h).json()
check(not ch["is_mock"] and ch["embed_snippet"] and ch["demo_url"], "create live website channel")
tok = ch["public_token"]
demo = visitor.get("/widget/demo", params={"token": tok})
check(demo.status_code == 200 and "/widget/loader.js" in demo.text, "demo store page embeds loader")
check("javascript" in visitor.get("/widget/loader.js").headers["content-type"], "loader.js served")
frame = visitor.get("/widget/frame", params={"token": tok})
check(frame.status_code == 200 and "frame-ancestors" in frame.headers["content-security-policy"], "chat frame served with CSP")
check(visitor.get("/widget/frame.js").status_code == 200, "frame.js served")
wapi = f"/api/public/widget/{tok}"
check(visitor.get(f"{wapi}/config").json()["business_name"] == "Smoke Boutique", "widget config (no auth)")
sess = {"X-Widget-Session": visitor.post(f"{wapi}/sessions", json={"name": "Otieno"}).json()["session_token"]}
r = visitor.post(f"{wapi}/messages", json={"content": "How much are the blue straight jeans?"}, headers=sess).json()
print("     Widget AI:", r["messages"][-1]["content"])
check(r["messages"][-1]["role"] == "assistant" and "KSh 1,400" in r["messages"][-1]["content"], "visitor gets grounded AI reply")
wconv = next(x for x in c.get(f"{base}/conversations", headers=h).json() if x["channel"]["type"] == "website")
check(wconv["contact"]["name"] == "Otieno", "widget conversation appears in dashboard inbox")
c.post(f"{base}/conversations/{wconv['id']}/messages", json={"content": "Hello Otieno, Jane here."}, headers=h)
polled = visitor.get(f"{wapi}/messages", headers=sess).json()["messages"]
check(polled[-1] == {**polled[-1], "role": "agent", "content": "Hello Otieno, Jane here."}, "visitor receives team reply by polling")

# --- Team invitations & assignment -------------------------------------------
mate_email = f"mate-{uuid.uuid4().hex[:8]}@example.com"
inv = c.post(f"{base}/invitations", json={"email": mate_email, "role": "member"}, headers=h).json()
check(inv["invite_url"].startswith("http") and "/invite/" in inv["invite_url"], "create invitation link")
itoken = inv["invite_url"].rsplit("/invite/", 1)[1]
check(c.get(f"/invite/{itoken}").status_code == 200, "dashboard serves invite page route")
check(c.get(f"/api/invitations/{itoken}").json()["workspace_name"] == "Smoke Boutique", "invitation preview (no auth)")
mr = c.post("/api/auth/register", json={"full_name": "Mate Smoke", "email": mate_email, "password": "smoke-test-password-2"}).json()
mh = {"Authorization": f"Bearer {mr['access_token']}"}
check(c.post(f"/api/invitations/{itoken}/accept", headers=mh).json()["role"] == "member", "invitee accepts")
check(len(c.get(f"{base}/members", headers=mh).json()) == 2, "team has two members")
a = c.patch(f"{base}/conversations/{cid}", json={"assignee_id": mr["user"]["id"]}, headers=h).json()
check(a["assignee"]["full_name"] == "Mate Smoke", "assign conversation to teammate")
c.patch(f"{base}/conversations/{cid}", json={"status": "open"}, headers=h)  # was resolved above
check([x["id"] for x in c.get(f"{base}/conversations?view=mine", headers=mh).json()] == [cid], "teammate sees it under 'mine'")
check(c.get(f"{base}/invitations", headers=mh).status_code == 403, "member cannot manage invitations")

check(c.delete(base, headers=h).status_code == 204, "cleanup workspace")
print("ALL SMOKE CHECKS PASSED")
