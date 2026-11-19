"""Public website chat widget."""

import pytest

from tests.conftest import add_product, make_workspace, register


@pytest.fixture()
def site(client, owner):
    add_product(client, owner, "Black Skinny Jeans", 1500, [("Black", "28", 4)], category="Jeans", tags=["jeans"])
    ch = client.post(f"{owner['base']}/channels", json={"type": "website", "name": "Shop website"}, headers=owner["headers"])
    assert ch.status_code == 201, ch.text
    return {**owner, "channel": ch.json(), "api": f"/api/public/widget/{ch.json()['public_token']}"}


def start(client, site, name="Achieng"):
    r = client.post(f"{site['api']}/sessions", json={"name": name})
    assert r.status_code == 201, r.text
    return {"X-Widget-Session": r.json()["session_token"]}


def test_website_channel_is_real_with_token_and_snippet(site):
    ch = site["channel"]
    assert ch["is_mock"] is False
    assert ch["public_token"].startswith("wdg_")
    assert ch["public_token"] in ch["embed_snippet"] and "/widget/loader.js" in ch["embed_snippet"]


def test_public_config_needs_no_auth(client, site):
    r = client.get(f"{site['api']}/config")
    assert r.status_code == 200
    assert r.json() == {
        "business_name": "Nairobi Threads",
        "channel_name": "Shop website",
        "greeting": "Hi! How can I help you today?",
        "online": True,
    }
    assert client.get("/api/public/widget/wdg_nope/config").status_code == 404


def test_visitor_chat_reaches_inbox_and_gets_ai_reply(client, site):
    s = start(client, site)
    r = client.post(f"{site['api']}/messages", json={"content": "Do you have black jeans in size 28?"}, headers=s)
    assert r.status_code == 201, r.text
    msgs = r.json()["messages"]
    assert [m["role"] for m in msgs] == ["customer", "assistant"]
    assert "KSh 1,500" in msgs[1]["content"]
    assert set(msgs[1]) == {"id", "role", "content", "created_at"}  # no internal metadata leaked

    inbox = client.get(f"{site['base']}/conversations", headers=site["headers"]).json()
    assert inbox[0]["channel"]["type"] == "website" and inbox[0]["contact"]["name"] == "Achieng"


def test_agent_reply_visible_but_private_notes_hidden(client, site):
    s = start(client, site)
    client.post(f"{site['api']}/messages", json={"content": "I want to talk to a human"}, headers=s)
    conv_id = client.get(f"{site['base']}/conversations", headers=site["headers"]).json()[0]["id"]
    h = site["headers"]
    client.post(f"{site['base']}/conversations/{conv_id}/messages", json={"content": "internal: VIP", "is_private": True}, headers=h)
    client.post(f"{site['base']}/conversations/{conv_id}/messages", json={"content": "Hi, I'm Jane from the team."}, headers=h)

    all_msgs = client.get(f"{site['api']}/messages", headers=s).json()["messages"]
    contents = [m["content"] for m in all_msgs]
    assert "Hi, I'm Jane from the team." in contents
    assert not any("VIP" in c for c in contents)
    assert not any("Handed over" in c or "took over" in c for c in contents)  # activity hidden
    assert all_msgs[-1]["role"] == "agent"

    # Incremental polling
    after = all_msgs[-1]["created_at"]
    assert client.get(f"{site['api']}/messages", params={"after": after}, headers=s).json()["messages"] == []


def test_session_token_validation(client, site, owner):
    s = start(client, site)
    # Missing / garbage session
    assert client.post(f"{site['api']}/messages", json={"content": "hi"}).status_code == 401
    assert client.post(f"{site['api']}/messages", json={"content": "hi"}, headers={"X-Widget-Session": "x"}).status_code == 401
    # Dashboard access token is not a widget session
    assert client.get(f"{site['api']}/messages", headers={"X-Widget-Session": owner["headers"]["Authorization"][7:]}).status_code == 401

    # A session from another business's widget can't be used here
    h2, _ = register(client)
    ws2 = make_workspace(client, h2, "Other Shop")
    ch2 = client.post(f"/api/workspaces/{ws2['id']}/channels", json={"type": "website", "name": "Other"}, headers=h2).json()
    api2 = f"/api/public/widget/{ch2['public_token']}"
    s2 = {"X-Widget-Session": client.post(f"{api2}/sessions", json={}).json()["session_token"]}
    assert client.get(f"{site['api']}/messages", headers=s2).status_code == 401
    assert client.get(f"{api2}/messages", headers=s).status_code == 401


def test_rotate_token_invalidates_old_embed(client, site):
    old_api = site["api"]
    r = client.post(f"{site['base']}/channels/{site['channel']['id']}/rotate-token", headers=site["headers"])
    new_token = r.json()["public_token"]
    assert new_token != site["channel"]["public_token"]
    assert client.get(f"{old_api}/config").status_code == 404
    assert client.get(f"/api/public/widget/{new_token}/config").status_code == 200


def test_disconnected_channel_refuses_chat(client, site):
    s = start(client, site)
    client.patch(f"{site['base']}/channels/{site['channel']['id']}", json={"status": "disconnected"}, headers=site["headers"])
    assert client.get(f"{site['api']}/config").json()["online"] is False
    assert client.post(f"{site['api']}/sessions", json={}).status_code == 409
    assert client.post(f"{site['api']}/messages", json={"content": "hi"}, headers=s).status_code == 409


def test_message_rate_limit(client, site):
    s = start(client, site)
    codes = [client.post(f"{site['api']}/messages", json={"content": "hello"}, headers=s).status_code for _ in range(21)]
    assert codes[:20] == [201] * 20 and codes[20] == 429


def test_session_rate_limit(client, site):
    codes = [client.post(f"{site['api']}/sessions", json={}).status_code for _ in range(21)]
    assert codes[:20] == [201] * 20 and codes[20] == 429


def test_message_validation(client, site):
    s = start(client, site)
    assert client.post(f"{site['api']}/messages", json={"content": ""}, headers=s).status_code == 422
    assert client.post(f"{site['api']}/messages", json={"content": "x" * 2001}, headers=s).status_code == 422
    assert client.post(f"{site['api']}/sessions", json={"email": "not-an-email"}).status_code == 422


def test_allowed_origins_drive_frame_ancestors(client, site):
    token = site["channel"]["public_token"]
    r = client.get("/widget/frame", params={"token": token})
    assert r.status_code == 200 and "frame-ancestors *" in r.headers["content-security-policy"]

    bad = client.patch(
        f"{site['base']}/channels/{site['channel']['id']}", json={"allowed_origins": ["javascript:alert(1)"]}, headers=site["headers"]
    )
    assert bad.status_code == 422
    ok = client.patch(
        f"{site['base']}/channels/{site['channel']['id']}",
        json={"allowed_origins": ["https://Shop.Example.com/"]},
        headers=site["headers"],
    )
    assert ok.json()["allowed_origins"] == ["https://shop.example.com"]
    r = client.get("/widget/frame", params={"token": token})
    assert "frame-ancestors https://shop.example.com" in r.headers["content-security-policy"]
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert client.get("/widget/frame", params={"token": "wdg_nope"}).status_code == 404


def test_static_assets_and_demo(client, site):
    js = client.get("/widget/loader.js")
    assert js.status_code == 200 and "javascript" in js.headers["content-type"]
    assert client.get("/widget/frame.js").status_code == 200
    token = site["channel"]["public_token"]
    demo = client.get("/widget/demo", params={"token": token})
    assert demo.status_code == 200 and token in demo.text and "not a real store" in demo.text


def test_cannot_create_or_delete_test_channel(client, owner):
    assert client.post(f"{owner['base']}/channels", json={"type": "test", "name": "x"}, headers=owner["headers"]).status_code == 422
    test_ch = client.get(f"{owner['base']}/channels", headers=owner["headers"]).json()[0]
    assert client.delete(f"{owner['base']}/channels/{test_ch['id']}", headers=owner["headers"]).status_code == 422
