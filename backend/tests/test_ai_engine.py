"""End-to-end AI reply behaviour through the simulator endpoint."""

import pytest

from tests.conftest import add_product


@pytest.fixture()
def shop(client, owner):
    add_product(
        client, owner, "Black Skinny Jeans", 1500,
        [("Black", "28", 4), ("Black", "30", 0)], category="Jeans", tags=["denim", "jeans"],
        images=["https://example.com/jeans.jpg"],
    )
    add_product(client, owner, "Blue Straight Jeans", 1400, [("Blue", "28", 2)], category="Jeans", tags=["denim", "jeans"])
    add_product(client, owner, "Red Floral Dress", 2200, [("Red", "M", 0)], category="Dresses", tags=["dress"])
    add_product(client, owner, "Wrap Midi Dress", 2400, [("Blue", "M", 2), ("Black", "M", 1)], category="Dresses", tags=["dress"])
    # Draft products must never be mentioned.
    add_product(client, owner, "Secret Leather Jacket", 9000, [("Black", "M", 5)], category="Jackets", status="draft")
    return owner


def ask(client, shop, text, conv_id=None):
    if conv_id:
        r = client.post(f"{shop['base']}/conversations/{conv_id}/simulate", json={"content": text}, headers=shop["headers"])
        assert r.status_code == 200, r.text
    else:
        r = client.post(f"{shop['base']}/conversations/simulate", json={"content": text}, headers=shop["headers"])
        assert r.status_code == 201, r.text
    return r.json()


def test_in_stock_answer_with_price(client, shop):
    res = ask(client, shop, "Do you have black jeans in size 28?")
    reply = res["ai_reply"]["content"]
    assert "Black Skinny Jeans" in reply and "KSh 1,500" in reply and "28" in reply
    assert reply.startswith("Yes!")
    assert "pictures" in reply
    assert res["conversation"]["needs_human"] is False
    assert res["conversation"]["ai_intent"] == "product_inquiry"


def test_out_of_stock_recommends_verified_alternatives(client, shop):
    res = ask(client, shop, "Is the red floral dress available in size M?")
    reply = res["ai_reply"]["content"]
    assert "out of stock" in reply
    assert "Wrap Midi Dress" in reply  # similar, in stock in size M
    assert "Red Floral Dress" in reply


def test_out_of_stock_size_offers_other_sizes(client, shop):
    res = ask(client, shop, "black skinny jeans size 30 please")
    reply = res["ai_reply"]["content"]
    assert "out of stock" in reply and "size 28" in reply


def test_draft_products_never_mentioned(client, shop):
    res = ask(client, shop, "Do you have a leather jacket?")
    assert "Secret" not in res["ai_reply"]["content"]
    assert res["conversation"]["needs_human"] is True


def test_handover_keyword_and_notification(client, shop):
    res = ask(client, shop, "I want to speak to a human please")
    conv = res["conversation"]
    assert conv["needs_human"] and conv["handled_by"] == "human"
    notes = client.get(f"{shop['base']}/notifications", headers=shop["headers"]).json()
    assert notes[0]["type"] == "handover" and notes[0]["conversation_id"] == conv["id"]

    # While a human owns it, the AI stays silent.
    res2 = ask(client, shop, "hello?", conv["id"])
    assert res2["ai_reply"] is None


def test_greeting_and_policy(client, shop):
    client.patch(
        f"{shop['base']}/assistant",
        json={"business_policies": "We deliver within Nairobi in 24 hours for KSh 200. Returns accepted within 7 days."},
        headers=shop["headers"],
    )
    res = ask(client, shop, "Hello")
    assert res["ai_reply"]["content"] == "Hi! How can I help you today?"
    res = ask(client, shop, "Do you do delivery?", res["conversation"]["id"])
    assert "24 hours" in res["ai_reply"]["content"]
    assert res["conversation"]["needs_human"] is False


def test_missing_policy_hands_over(client, shop):
    res = ask(client, shop, "What payment methods do you take?")
    assert res["conversation"]["needs_human"] is True


def test_auto_reply_disabled(client, shop):
    client.patch(f"{shop['base']}/assistant", json={"auto_reply_enabled": False}, headers=shop["headers"])
    res = ask(client, shop, "Do you have black jeans in size 28?")
    assert res["ai_reply"] is None and res["conversation"]["needs_human"] is True


def test_tone_changes_phrasing(client, shop):
    client.patch(f"{shop['base']}/assistant", json={"tone": "professional"}, headers=shop["headers"])
    res = ask(client, shop, "Do you have black jeans in size 28?")
    assert res["ai_reply"]["content"].startswith("Yes, ")


def test_catalogue_overview(client, shop):
    res = ask(client, shop, "What products do you sell?")
    reply = res["ai_reply"]["content"]
    assert "Dresses" in reply and "Jeans" in reply and "Jackets" not in reply
