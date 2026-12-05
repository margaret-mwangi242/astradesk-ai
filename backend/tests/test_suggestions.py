"""Catalogue suggestions: rules, customer-request learning, owner approval, LLM guard."""

from types import SimpleNamespace

import pytest

from app.api.routes import suggestions as route
from app.services import product_suggestions as ps
from tests.conftest import add_product, make_workspace, register


def P(name, category="", description="", tags=None, variants=()):
    return SimpleNamespace(name=name, category=category, description=description, tags=tags or [],
                           variants=[SimpleNamespace(color=c, size=s) for c, s in variants])


# --------------------------------------------------------------------------- rules (pure)


def test_category_prefers_existing_categories():
    assert ps.suggest_category(P("Floral Midi Dress"), ["Dresses", "Bags"])[0] == "Dresses"
    assert ps.suggest_category(P("Leather Tote"), [])[0] == "Bags"
    assert ps.suggest_category(P("Kitenge Wrap"), ["Kitenge"])[0] == "Kitenge"
    assert ps.suggest_category(P("Mystery Item"), []) is None
    assert ps.suggest_category(P("Floral Dress", category="Sale"), []) is None  # never overwrite


def test_rule_tags_are_synonyms_not_colours_or_existing_words():
    tags, reason = ps.suggest_rule_tags(P("Black Skinny Jeans", tags=["denim"]), exclude=set())
    assert set(tags) == {"trousers", "pants", "suruali", "slacks"}
    assert "black" not in tags and "denim" not in tags and '"jeans"' in reason
    assert ps.suggest_rule_tags(P("Mystery Item"), exclude=set()) is None


def test_description_draft_uses_only_product_facts():
    d = ps.draft_description(P("Wrap Dress", category="Dresses", variants=[("Blue", "M"), ("Black", "M"), ("Black", "L")]))
    assert d == "Wrap Dress from our Dresses collection. Comes in Black and Blue. Sizes: M, L."
    assert ps.draft_description(P("Wrap Dress", description="Already written")) is None
    assert ps.draft_description(P("Plain Thing")) is None  # nothing beyond the name


def test_faithfulness_guard():
    p = P("Black Skinny Jeans", variants=[("Black", "28")])
    draft = "Black Skinny Jeans. Comes in Black. Sizes: 28."
    assert ps.description_is_faithful(p, draft, "Classic black skinny jeans, available in size 28.")
    assert not ps.description_is_faithful(p, draft, "Black skinny jeans in sizes 28 and 30.")  # new number
    assert not ps.description_is_faithful(p, draft, "Black or red skinny jeans.")  # new colour


# --------------------------------------------------------------------------- API


def gen(client, o):
    r = client.post(f"{o['base']}/products/suggestions/generate", headers=o["headers"])
    assert r.status_code == 200, r.text
    return client.get(f"{o['base']}/products/suggestions", headers=o["headers"]).json()


def test_generate_accept_edit_dismiss(client, owner):
    add_product(client, owner, "Floral Midi Dress", 2200, [("Red", "M", 1)], category="", description="", tags=[])
    add_product(client, owner, "Leather Handbag", 3500, [("Brown", None, 1)], category="Bags", description="Lovely bag", tags=["bag"])
    s = gen(client, owner)
    by = {(x["product_name"], x["field"]): x for x in s}
    assert {x["field"] for x in s} <= {"category", "tags", "description"}  # never price/stock/colour/size
    assert by[("Floral Midi Dress", "category")]["value"] == "Dresses"
    assert "gown" in by[("Floral Midi Dress", "tags")]["value"]
    assert by[("Floral Midi Dress", "description")]["value"].startswith("Floral Midi Dress.")
    assert set(by[("Leather Handbag", "tags")]["value"]) == {"purse", "mkoba"}
    assert ("Leather Handbag", "category") not in by and ("Leather Handbag", "description") not in by

    base, h = owner["base"], owner["headers"]
    a = client.post(f"{base}/products/suggestions/{by[('Floral Midi Dress', 'category')]['id']}/accept", json={}, headers=h)
    assert a.status_code == 200 and a.json()["status"] == "accepted"
    t = client.post(f"{base}/products/suggestions/{by[('Floral Midi Dress', 'tags')]['id']}/accept", json={"value": ["gown", "frock"]}, headers=h)
    assert t.status_code == 200
    d = client.post(f"{base}/products/suggestions/{by[('Floral Midi Dress', 'description')]['id']}/accept",
                    json={"value": "A light floral midi dress."}, headers=h)
    assert d.status_code == 200
    dress = next(p for p in client.get(f"{base}/products", headers=h).json() if p["name"] == "Floral Midi Dress")
    assert dress["category"] == "Dresses" and dress["tags"] == ["gown", "frock"] and dress["description"] == "A light floral midi dress."
    assert dress["status"] == "approved"  # status untouched

    client.post(f"{base}/products/suggestions/{by[('Leather Handbag', 'tags')]['id']}/dismiss", headers=h)
    again = {(x["product_name"], x["field"]) for x in gen(client, owner)}
    assert ("Leather Handbag", "tags") not in again  # dismissed stays dismissed
    assert ("Floral Midi Dress", "category") not in again and ("Floral Midi Dress", "description") not in again
    assert client.post(f"{base}/products/suggestions/{by[('Leather Handbag', 'tags')]['id']}/accept", json={}, headers=h).status_code == 409


def test_conflict_when_field_filled_meanwhile(client, owner):
    p = add_product(client, owner, "Wrap Dress", 2400, [("Blue", "M", 1)], category="Dresses", description="")
    s = next(x for x in gen(client, owner) if x["field"] == "description")
    client.patch(f"{owner['base']}/products/{p['id']}", json={"description": "Owner's own words"}, headers=owner["headers"])
    r = client.post(f"{owner['base']}/products/suggestions/{s['id']}/accept", json={}, headers=owner["headers"])
    assert r.status_code == 409
    assert client.get(f"{owner['base']}/products/{p['id']}", headers=owner["headers"]).json()["description"] == "Owner's own words"


def test_validation_and_isolation(client, owner):
    add_product(client, owner, "Floral Dress", 2200, [("Red", "M", 1)], category="")
    s = {x["field"]: x for x in gen(client, owner)}
    base, h = owner["base"], owner["headers"]
    assert client.post(f"{base}/products/suggestions/{s['tags']['id']}/accept", json={"value": "gown"}, headers=h).status_code == 422
    assert client.post(f"{base}/products/suggestions/{s['category']['id']}/accept", json={"value": "  "}, headers=h).status_code == 422
    h2, _ = register(client)
    ws2 = make_workspace(client, h2, "Other")
    assert client.post(f"/api/workspaces/{ws2['id']}/products/suggestions/{s['category']['id']}/accept", json={}, headers=h2).status_code == 404
    assert client.get(f"{base}/products/suggestions", headers=h2).status_code == 404
    assert client.get(f"/api/workspaces/{ws2['id']}/products/suggestions", headers=h2).json() == []


def test_customer_requests_close_the_loop(client, owner):
    """A customer asks for 'trousers' -> unmatched -> suggestion -> owner accepts -> the AI now answers."""
    add_product(client, owner, "Black Skinny Jeans", 1500, [("Black", "28", 3)], category="Jeans", tags=[], description="Stretch denim")
    ask = lambda: client.post(f"{owner['base']}/conversations/simulate", json={"content": "Do you have trousers?"}, headers=owner["headers"]).json()  # noqa: E731
    first = ask()
    assert "Black Skinny Jeans" not in first["ai_reply"]["content"] and first["conversation"]["needs_human"]
    ask()

    s = gen(client, owner)
    req = next(x for x in s if x["source"] == "customer_requests")
    assert req["field"] == "tags" and req["value"] == ["trousers"] and '"trousers" (2x)' in req["reason"]
    rule = next(x for x in s if x["source"] == "rules" and x["field"] == "tags")
    assert "trousers" not in rule["value"]  # not duplicated across suggestions

    client.post(f"{owner['base']}/products/suggestions/{req['id']}/accept", json={}, headers=owner["headers"])
    after = ask()
    assert "Black Skinny Jeans" in after["ai_reply"]["content"] and "KSh 1,500" in after["ai_reply"]["content"]
    assert after["conversation"]["needs_human"] is False


@pytest.mark.parametrize("rewriter,expected_source", [
    (lambda p, d: "A flowing floral midi dress, available in red and size M.", "llm"),
    (lambda p, d: "A flowing floral dress in red or green, sizes M and XL.", "rules"),  # adds a colour -> rejected
    (lambda p, d: (_ for _ in ()).throw(RuntimeError("quota")), "rules"),  # failure -> local draft
])
def test_llm_rewrite_is_guarded(client, owner, monkeypatch, rewriter, expected_source):
    monkeypatch.setattr(route, "get_description_rewriter", lambda: rewriter)
    add_product(client, owner, "Floral Midi Dress", 2200, [("Red", "M", 1)], category="Dresses", description="")
    d = next(x for x in gen(client, owner) if x["field"] == "description")
    assert d["source"] == expected_source
    if expected_source == "rules":
        assert d["value"] == "Floral Midi Dress from our Dresses collection. Comes in Red. Sizes: M."
