"""End-to-end smoke test of milestone 1 against running servers.

Usage:  python scripts/smoke_test.py [base_url]
Default base_url is the Vite dev server (http://127.0.0.1:5173), which proxies
/api to the backend - so this also verifies frontend/backend integration.
Creates a uniquely named fictional account and workspace, then deletes the workspace.
"""

import sys
import threading
import time
import uuid

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
BACKEND = (sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8000").rstrip("/")
c = httpx.Client(base_url=BASE, timeout=30)
visitor = httpx.Client(base_url=BACKEND, timeout=30)  # website visitors talk to the backend origin


class StreamWatcher:
    """Reads an SSE stream in a background thread and records (event, data, time)."""

    def __init__(self, client, url, headers):
        self.events, self.ready = [], threading.Event()
        self._stop = False
        self._t = threading.Thread(target=self._run, args=(client, url, headers), daemon=True)
        self._t.start()
        check(self.ready.wait(10), f"stream connected: {url}")

    def _run(self, client, url, headers):
        with client.stream("GET", url, headers=headers, timeout=None) as r:
            name = None
            for line in r.iter_lines():
                if self._stop:
                    return
                if line.startswith("event: "):
                    name = line[7:]
                elif line.startswith("data: "):
                    if name == "ready":
                        self.ready.set()
                    self.events.append((name, line[6:], time.monotonic()))

    def wait_for(self, name, since, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for n, data, t in self.events:
                if n == name and t >= since:
                    return t - since
            time.sleep(0.02)
        return None

    def stop(self):
        self._stop = True


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        sys.exit(1)


for _ in range(50):
    try:
        if httpx.get(f"{BACKEND}/health", timeout=2).status_code == 200:
            break
    except httpx.HTTPError:
        pass
    time.sleep(0.2)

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

# --- CSV import (same content as the template in frontend/src/components/CsvImport.tsx) ---
template = (
    "name,price,description,category,tags,image_urls,color,size,stock,sku,variant_price\n"
    'Black Skinny Jeans,1500,Stretch denim,Jeans,"denim, jeans",https://example.com/jeans.jpg,Black,28,4,BSJ-28,\n'
    "Black Skinny Jeans,1500,,,,,Black,30,2,BSJ-30,\n"
    "Leather Handbag,3500,Brown leather bag,Bags,bag,,Brown,,2,LH-01,\n"
)
files ={"file": ("products.csv", template.encode(), "text/csv")}
pv = c.post(f"{base}/products/import", params={"dry_run": "true"}, files=files, headers=h).json()
check(pv["counts"] == {"create": 1, "update": 0, "skip": 1} and not pv["errors"], "CSV preview via proxy: 1 new, existing jeans skipped")
im = c.post(f"{base}/products/import", params={"dry_run": "false"}, files=files, headers=h).json()
check(im["counts"]["create"] == 1, "CSV import creates the new product")
bag = next(p for p in c.get(f"{base}/products", params={"q": "handbag"}, headers=h).json())
check(bag["status"] == "draft" and bag["source"] == "csv_import", "imported product is a draft from CSV")
c.post(f"{base}/products/{bag['id']}/approve", headers=h)
r = c.post(f"{base}/conversations/simulate", json={"content": "Do you have a leather handbag?"}, headers=h).json()
check("Leather Handbag" in r["ai_reply"]["content"] and "3,500" in r["ai_reply"]["content"], "AI answers from approved CSV product")

# --- Catalogue suggestions (learn from an unmatched customer word) -----------
miss = c.post(f"{base}/conversations/simulate", json={"content": "Do you sell trousers?"}, headers=h).json()
check("Jeans" not in miss["ai_reply"]["content"], "unmatched request before suggestions")
c.post(f"{base}/products/suggestions/generate", headers=h)
sug = c.get(f"{base}/products/suggestions", headers=h).json()
req = [x for x in sug if x["source"] == "customer_requests" and "trousers" in x["value"]]
check(len(req) >= 1, "suggestion created from the customer's word 'trousers'")
c.post(f"{base}/products/suggestions/{req[0]['id']}/accept", json={}, headers=h)
hit = c.post(f"{base}/conversations/simulate", json={"content": "Do you sell trousers?"}, headers=h).json()
print("     After accepting:", hit["ai_reply"]["content"])
check("Jeans" in hit["ai_reply"]["content"], "AI answers 'trousers' after the owner accepts the suggestion")

# --- Daily summary ---------------------------------------------------------
sm = c.get(f"{base}/summaries/today", headers=h).json()
print("     Summary:", " | ".join(sm["highlights"]))
check(sm["partial"] and sm["new_conversations"] == 4 and sm["handovers"] == 2 and sm["highlights"], "today-so-far summary via proxy")
check(c.get(f"{base}/summaries", headers=h).status_code == 200, "stored summaries list")
wk = c.get(f"{base}/summaries/week/current", headers=h).json()
print("     Week:", " | ".join(wk["highlights"]))
check(wk["period"] == "week" and wk["new_conversations"] == 4 and len(wk["daily_breakdown"]) == 7, "this-week report via proxy")
check(c.get(f"{base}/summaries", params={"period": "week"}, headers=h).status_code == 200, "stored weekly list")

# --- Business settings -------------------------------------------------------
st = c.patch(base, json={"timezone": "Africa/Nairobi", "weekly_report_enabled": False}, headers=h).json()
check(st["timezone"] == "Africa/Nairobi" and st["weekly_report_enabled"] is False and st["daily_summary_enabled"], "update settings via proxy")
check(c.patch(base, json={"timezone": "Mars/Olympus"}, headers=h).status_code == 422, "invalid timezone rejected")
check(c.get(f"/w/{ws['id']}/settings").status_code == 200, "dashboard serves settings route")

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

# --- Live updates --------------------------------------------------------------
dash = StreamWatcher(httpx.Client(base_url=BASE), f"{base}/events", h)  # through the Vite proxy
vis = StreamWatcher(httpx.Client(base_url=BACKEND), f"{wapi}/events", sess)
t0 = time.monotonic()
visitor.post(f"{wapi}/messages", json={"content": "Do you have dresses?"}, headers=sess)
lat = dash.wait_for("conversation.updated", t0)
check(lat is not None, f"dashboard receives live event for visitor message ({lat and round(lat*1000)} ms)")
t1 = time.monotonic()
c.post(f"{base}/conversations/{wconv['id']}/messages", json={"content": "Live reply from Jane"}, headers=h)
lat = vis.wait_for("message", t1)
check(lat is not None, f"visitor stream receives live hint for team reply ({lat and round(lat*1000)} ms)")
t2 = time.monotonic()
c.post(f"{base}/conversations/{wconv['id']}/messages", json={"content": "private", "is_private": True}, headers=h)
check(vis.wait_for("message", t2, timeout=1.5) is None, "private note does NOT signal the visitor")
dash.stop(); vis.stop()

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
