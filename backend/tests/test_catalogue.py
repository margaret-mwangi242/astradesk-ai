from tests.conftest import add_product


def test_product_crud_and_variants(client, owner):
    p = add_product(client, owner, "Black Jeans", 1500, [("Black", "28", 4), ("Black", "30", 0)], status="draft")
    assert p["currency"] == "KES" and p["status"] == "draft" and p["total_stock"] == 4
    assert "images" in p["missing_fields"]

    v28 = next(v for v in p["variants"] if v["size"] == "28")
    r = client.patch(
        f"{owner['base']}/products/{p['id']}",
        json={"price": "1600", "variants": [{"id": v28["id"], "color": "Black", "size": "28", "stock_quantity": 1}]},
        headers=owner["headers"],
    )
    body = r.json()
    assert body["price"] == "1600.00" and len(body["variants"]) == 1 and body["variants"][0]["id"] == v28["id"]

    approved = client.post(f"{owner['base']}/products/{p['id']}/approve", headers=owner["headers"]).json()
    assert approved["status"] == "approved"
    listed = client.get(f"{owner['base']}/products?status=approved", headers=owner["headers"]).json()
    assert [x["id"] for x in listed] == [p["id"]]
    assert client.get(f"{owner['base']}/products?q=jeans", headers=owner["headers"]).json()
    assert client.delete(f"{owner['base']}/products/{p['id']}", headers=owner["headers"]).status_code == 204
    assert client.get(f"{owner['base']}/products", headers=owner["headers"]).json() == []


def test_validation(client, owner):
    r = client.post(f"{owner['base']}/products", json={"name": "X", "price": "-5"}, headers=owner["headers"])
    assert r.status_code == 422
    r = client.post(
        f"{owner['base']}/products",
        json={"name": "X", "price": "5", "variants": [{"stock_quantity": -1}]},
        headers=owner["headers"],
    )
    assert r.status_code == 422


def test_mock_import_creates_drafts_needing_review(client, owner):
    r = client.post(f"{owner['base']}/products/mock-import", headers=owner["headers"])
    assert r.status_code == 201
    items = r.json()
    assert len(items) >= 3
    assert all(p["status"] == "draft" and p["source"] == "mock_import" for p in items)
    assert any("description" in p["missing_fields"] for p in items)
