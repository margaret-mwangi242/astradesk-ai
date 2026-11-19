"""Workspace data isolation: users must never see or modify another workspace's data."""

from tests.conftest import add_product, make_workspace, register


def test_cross_workspace_access_is_denied(client, owner):
    product = add_product(client, owner, "Gold Necklace", 5000, [("Gold", None, 3)])
    sim = client.post(f"{owner['base']}/conversations/simulate", json={"content": "hi"}, headers=owner["headers"])
    conv_id = sim.json()["conversation"]["id"]
    channel_id = client.get(f"{owner['base']}/channels", headers=owner["headers"]).json()[0]["id"]

    intruder_headers, _ = register(client)
    intruder_ws = make_workspace(client, intruder_headers, "Other Shop")
    other = f"/api/workspaces/{intruder_ws['id']}"

    # Direct access to the victim workspace -> 404
    for path in ["", "/products", "/conversations", "/assistant", "/channels", "/insights", "/notifications"]:
        assert client.get(f"{owner['base']}{path}", headers=intruder_headers).status_code == 404, path

    # Using the victim's object ids inside the intruder's own workspace -> 404
    assert client.get(f"{other}/products/{product['id']}", headers=intruder_headers).status_code == 404
    assert client.patch(f"{other}/products/{product['id']}", json={"price": "1"}, headers=intruder_headers).status_code == 404
    assert client.delete(f"{other}/products/{product['id']}", headers=intruder_headers).status_code == 404
    assert client.get(f"{other}/conversations/{conv_id}", headers=intruder_headers).status_code == 404
    assert (
        client.post(f"{other}/conversations/{conv_id}/messages", json={"content": "x"}, headers=intruder_headers).status_code
        == 404
    )
    assert (
        client.post(
            f"{other}/conversations/simulate", json={"content": "hi", "channel_id": channel_id}, headers=intruder_headers
        ).status_code
        == 404
    )
    # Intruder's lists are empty
    assert client.get(f"{other}/products", headers=intruder_headers).json() == []
    assert client.get(f"{other}/conversations", headers=intruder_headers).json() == []
    # Victim's product untouched
    assert client.get(f"{owner['base']}/products/{product['id']}", headers=owner["headers"]).json()["price"] == "5000.00"


def test_ai_only_uses_own_workspace_catalogue(client, owner):
    add_product(client, owner, "Gold Necklace", 5000, [("Gold", None, 3)], category="Jewelry")
    h2, _ = register(client)
    ws2 = make_workspace(client, h2, "Clothes Shop")
    r = client.post(
        f"/api/workspaces/{ws2['id']}/conversations/simulate", json={"content": "Do you have a gold necklace?"}, headers=h2
    )
    reply = r.json()["ai_reply"]["content"]
    assert "Necklace" not in reply
    assert r.json()["conversation"]["needs_human"] is True
