from tests.conftest import add_product


def test_inbox_takeover_reply_handback_resolve(client, owner):
    add_product(client, owner, "Black Jeans", 1500, [("Black", "28", 3)], category="Jeans")
    h, base = owner["headers"], owner["base"]
    conv = client.post(f"{base}/conversations/simulate", json={"content": "black jeans size 28?", "contact_name": "Amina"}, headers=h).json()["conversation"]
    cid = conv["id"]
    assert conv["contact"]["name"] == "Amina"

    listed = client.get(f"{base}/conversations", headers=h).json()
    assert listed[0]["id"] == cid and listed[0]["last_message_preview"]
    assert client.get(f"{base}/conversations?view=needs_human", headers=h).json() == []
    assert len(client.get(f"{base}/conversations?view=ai", headers=h).json()) == 1

    # Private note does not take over
    client.post(f"{base}/conversations/{cid}/messages", json={"content": "VIP", "is_private": True}, headers=h)
    assert client.get(f"{base}/conversations/{cid}", headers=h).json()["handled_by"] == "ai"

    # Agent reply takes over
    r = client.post(f"{base}/conversations/{cid}/messages", json={"content": "Hi Amina, I'm here."}, headers=h)
    assert r.status_code == 201 and r.json()["sender_type"] == "agent"
    d = client.get(f"{base}/conversations/{cid}", headers=h).json()
    assert d["handled_by"] == "human" and d["assignee_id"] == owner["user"]["id"]
    assert any(m["message_type"] == "activity" and "took over" in m["content"] for m in d["messages"])

    # Hand back to AI, AI replies again
    client.patch(f"{base}/conversations/{cid}", json={"handled_by": "ai"}, headers=h)
    res = client.post(f"{base}/conversations/{cid}/simulate", json={"content": "black jeans size 28 again?"}, headers=h).json()
    assert res["ai_reply"] is not None

    # Resolve, then a new customer message reopens it
    d = client.patch(f"{base}/conversations/{cid}", json={"status": "resolved"}, headers=h).json()
    assert d["status"] == "resolved"
    assert len(client.get(f"{base}/conversations?view=resolved", headers=h).json()) == 1
    res = client.post(f"{base}/conversations/{cid}/simulate", json={"content": "hello"}, headers=h).json()
    assert res["conversation"]["status"] == "open"


def test_disconnected_channel_blocks_simulation_and_notifies(client, owner):
    h, base = owner["headers"], owner["base"]
    ch = client.post(f"{base}/channels", json={"type": "instagram", "name": "IG @shop"}, headers=h).json()
    assert ch["is_mock"] is True
    client.patch(f"{base}/channels/{ch['id']}", json={"status": "disconnected"}, headers=h)
    r = client.post(f"{base}/conversations/simulate", json={"content": "hi", "channel_id": ch["id"]}, headers=h)
    assert r.status_code == 409
    notes = client.get(f"{base}/notifications", headers=h).json()
    assert notes[0]["type"] == "integration_disconnected"
    assert client.post(f"{base}/notifications/{notes[0]['id']}/read", headers=h).status_code == 204
    assert client.get(f"{base}/notifications?unread_only=true", headers=h).json() == []


def test_insights(client, owner):
    h, base = owner["headers"], owner["base"]
    add_product(client, owner, "Leather Handbag", 3500, [("Brown", None, 0)], category="Bags", tags=["handbag", "bag"])
    add_product(client, owner, "Black Jeans", 1500, [("Black", "28", 3)], category="Jeans")
    for _ in range(3):
        client.post(f"{base}/conversations/simulate", json={"content": "Do you have the leather handbag?"}, headers=h)
    client.post(f"{base}/conversations/simulate", json={"content": "black jeans size 28?"}, headers=h)
    client.post(f"{base}/conversations/simulate", json={"content": "Do you have purple sneakers?"}, headers=h)

    data = client.get(f"{base}/insights", headers=h).json()
    assert data["conversations"]["total"] == 5
    assert data["out_of_stock_demand"][0] == {**data["out_of_stock_demand"][0], "name": "Leather Handbag", "count": 3}
    assert data["top_requested_products"][0]["name"] == "Leather Handbag"
    assert any("sneakers" in u["text"] for u in data["unmatched_requests"])
    assert data["conversations"]["needs_human"] >= 1
    assert data["messages"]["ai_replies"] == 5
    assert data["avg_first_response_seconds"] is not None
