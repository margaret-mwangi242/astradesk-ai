"""CSV catalogue import: parser and endpoint."""

from decimal import Decimal

import pytest

from app.services.csv_import import CsvImportError, parse_csv
from tests.conftest import add_product, register

GOOD = """name,price,description,category,tags,image_urls,color,size,stock,sku
Black Skinny Jeans,"KSh 1,500",Stretch denim,Jeans,"denim, jeans",https://example.com/j1.jpg,Black,28,4,BSJ-28
Black Skinny Jeans,1500,,,,,Black,30,0,BSJ-30
Leather Handbag,3500,Brown leather bag,Bags,bag,,Brown,,2,
"""


def upload(client, owner, content, dry_run=True, on_duplicate="skip", filename="products.csv"):
    if isinstance(content, str):
        content = content.encode("utf-8")
    return client.post(
        f"{owner['base']}/products/import",
        params={"dry_run": str(dry_run).lower(), "on_duplicate": on_duplicate},
        files={"file": (filename, content, "text/csv")},
        headers=owner["headers"],
    )


# --------------------------------------------------------------------------- parser


def test_parser_groups_variants_and_parses_prices():
    r = parse_csv(GOOD.encode())
    assert r.errors == [] and r.warnings == []
    jeans, bag = r.products
    assert jeans.name == "Black Skinny Jeans" and jeans.price == Decimal("1500.00")
    assert [(v.color, v.size, v.stock_quantity, v.sku) for v in jeans.variants] == [
        ("Black", "28", 4, "BSJ-28"), ("Black", "30", 0, "BSJ-30")]
    assert jeans.tags == ["denim", "jeans"] and jeans.image_urls == ["https://example.com/j1.jpg"]
    assert jeans.rows == [2, 3]
    assert bag.variants[0].size is None and bag.category == "Bags"


def test_parser_aliases_semicolons_bom_and_cp1252():
    text = "﻿Title;Unit Price;Colour;Qty;Extra\nCafé Mug;12,50;White;3;x\n"
    r = parse_csv(text.encode("utf-8"))
    assert r.products[0].name == "Café Mug" and r.products[0].price == Decimal("12.50")
    assert r.products[0].variants[0].stock_quantity == 3 and r.ignored_columns == ["Extra"]
    r2 = parse_csv("name,price\nCafé Mug,10\n".encode("cp1252"))
    assert r2.products[0].name == "Café Mug"


def test_parser_row_errors_and_warnings():
    text = (
        "name,price,stock,image_urls,color,size\n"
        ",100,1,,,\n"                              # missing name
        "Hat,abc,1,,,\n"                           # bad price
        "Cap,50,-2,,,\n"                           # negative stock
        "Scarf,30,1,javascript:alert(1),,\n"       # bad image url
        "Shirt,,1,,,\n"                            # missing price on first row
        "Tee,20,1,,Red,M\n"
        "Tee,25,2,,Red,M\n"                        # price differs + duplicate variant
    )
    r = parse_csv(text.encode())
    assert [e.row for e in r.errors] == [2, 3, 4, 5, 6]
    assert [p.name for p in r.products] == ["Tee"]
    assert r.products[0].variants[0].stock_quantity == 3
    assert len(r.warnings) == 2


@pytest.mark.parametrize(
    "raw,msg",
    [
        (b"", "empty"),
        (b"product_code,qty\nA,1\n", "'name' and 'price'"),
        (b"\xff\xfe\x00\x00" * 10, ""),  # binary junk -> either header error or decode error
        (b"name,price\n" + b"x,1\n" * 10 + b" " * (2 * 1024 * 1024), "2 MB"),
    ],
)
def test_parser_file_level_errors(raw, msg):
    with pytest.raises(CsvImportError) as exc:
        parse_csv(raw)
    assert msg in str(exc.value)


def test_parser_row_and_product_limits():
    rows = ("name,price,size\n" + "".join(f"Shirt,1,{i}\n" for i in range(5001))).encode()
    with pytest.raises(CsvImportError, match="Too many rows"):
        parse_csv(rows)
    products = ("name,price\n" + "".join(f"P{i},1\n" for i in range(1001))).encode()
    with pytest.raises(CsvImportError, match="Too many products"):
        parse_csv(products)


# --------------------------------------------------------------------------- endpoint


def test_dry_run_writes_nothing(client, owner):
    r = upload(client, owner, GOOD, dry_run=True)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["counts"] == {"create": 2, "update": 0, "skip": 0}
    assert body["items"][0] == {**body["items"][0], "name": "Black Skinny Jeans", "variants": 2, "total_stock": 4}
    assert client.get(f"{owner['base']}/products", headers=owner["headers"]).json() == []


def test_import_creates_drafts_used_by_ai_only_after_approval(client, owner):
    r = upload(client, owner, GOOD, dry_run=False)
    assert r.json()["counts"]["create"] == 2
    products = client.get(f"{owner['base']}/products", headers=owner["headers"]).json()
    assert {p["status"] for p in products} == {"draft"} and {p["source"] for p in products} == {"csv_import"}
    jeans = next(p for p in products if p["name"] == "Black Skinny Jeans")
    assert jeans["currency"] == "KES" and jeans["total_stock"] == 4

    ask = lambda: client.post(f"{owner['base']}/conversations/simulate", json={"content": "black skinny jeans size 28?"}, headers=owner["headers"]).json()  # noqa: E731
    assert "Black Skinny Jeans" not in ask()["ai_reply"]["content"]
    client.post(f"{owner['base']}/products/{jeans['id']}/approve", headers=owner["headers"])
    assert "KSh 1,500" in ask()["ai_reply"]["content"]


def test_duplicate_skip_and_update(client, owner):
    existing = add_product(client, owner, "Black Skinny Jeans", 1200, [("Black", "28", 1)], status="approved")
    v28_id = existing["variants"][0]["id"]

    r = upload(client, owner, GOOD, dry_run=False, on_duplicate="skip").json()
    assert r["counts"] == {"create": 1, "update": 0, "skip": 1}
    p = client.get(f"{owner['base']}/products/{existing['id']}", headers=owner["headers"]).json()
    assert p["price"] == "1200.00"

    r = upload(client, owner, GOOD.replace("Leather Handbag", "Tote Bag"), dry_run=False, on_duplicate="update").json()
    assert r["counts"] == {"create": 1, "update": 1, "skip": 0}
    p = client.get(f"{owner['base']}/products/{existing['id']}", headers=owner["headers"]).json()
    assert p["price"] == "1500.00" and p["status"] == "approved"  # owner data refresh keeps approval
    assert {(v["size"], v["stock_quantity"]) for v in p["variants"]} == {("28", 4), ("30", 0)}
    assert next(v for v in p["variants"] if v["size"] == "28")["id"] == v28_id  # variant id preserved
    assert p["description"] == "Stretch denim"


def test_endpoint_rejects_bad_files_and_reports_row_errors(client, owner):
    assert upload(client, owner, "foo,bar\n1,2\n").status_code == 422
    r = upload(client, owner, "name,price\nHat,abc\nCap,10\n").json()
    assert r["errors"] == [{"row": 2, "message": "'abc' is not a valid price"}]
    assert r["counts"]["create"] == 1


def test_import_is_workspace_scoped(client, owner):
    outsider, _ = register(client)
    r = client.post(
        f"{owner['base']}/products/import", files={"file": ("p.csv", GOOD.encode(), "text/csv")}, headers=outsider
    )
    assert r.status_code == 404
    # Same names in another workspace don't count as duplicates
    from tests.conftest import make_workspace

    ws2 = make_workspace(client, outsider, "Other")
    add_product(client, {"base": f"/api/workspaces/{ws2['id']}", "headers": outsider}, "Black Skinny Jeans", 1, [])
    assert upload(client, owner, GOOD).json()["counts"]["create"] == 2
