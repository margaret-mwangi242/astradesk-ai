from tests.conftest import make_workspace, register


def test_health(client):
    assert client.get("/health").json()["status"] == "healthy"


def test_register_login_me(client):
    headers, user = register(client, email="Owner@Example.com")
    assert user["email"] == "owner@example.com"
    me = client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200 and me.json()["id"] == user["id"]

    ok = client.post("/api/auth/login", json={"email": "owner@example.com", "password": "correct-horse-battery"})
    assert ok.status_code == 200 and ok.json()["access_token"]
    bad = client.post("/api/auth/login", json={"email": "owner@example.com", "password": "wrong-password!!"})
    assert bad.status_code == 401
    missing = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "whatever-pass"})
    assert missing.status_code == 401


def test_duplicate_email_rejected(client):
    register(client, email="dup@example.com")
    r = client.post(
        "/api/auth/register",
        json={"full_name": "X Y", "email": "DUP@example.com", "password": "another-long-pass"},
    )
    assert r.status_code == 409


def test_weak_password_rejected(client):
    r = client.post("/api/auth/register", json={"full_name": "X Y", "email": "a@example.com", "password": "short"})
    assert r.status_code == 422


def test_requires_auth(client):
    assert client.get("/api/workspaces").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_workspace_creation_bootstraps_assistant_and_test_channel(client):
    headers, _ = register(client)
    ws = make_workspace(client, headers)
    assert ws["role"] == "owner" and ws["currency"] == "KES"
    base = f"/api/workspaces/{ws['id']}"
    assert client.get(f"{base}/assistant", headers=headers).json()["status"] == "active"
    channels = client.get(f"{base}/channels", headers=headers).json()
    assert [c["type"] for c in channels] == ["test"]


def test_multiple_workspaces_per_account(client):
    headers, _ = register(client)
    make_workspace(client, headers, "Shop A")
    make_workspace(client, headers, "Shop B")
    names = [w["name"] for w in client.get("/api/workspaces", headers=headers).json()]
    assert names == ["Shop A", "Shop B"]


def test_update_and_delete_workspace(client):
    headers, _ = register(client)
    ws = make_workspace(client, headers)
    base = f"/api/workspaces/{ws['id']}"
    r = client.patch(base, json={"description": "Clothing store"}, headers=headers)
    assert r.json()["description"] == "Clothing store"
    assert client.delete(base, headers=headers).status_code == 204
    assert client.get(base, headers=headers).status_code == 404


def test_login_rate_limited_after_repeated_failures(client):
    register(client, email="victim@example.com")
    for _ in range(10):
        r = client.post("/api/auth/login", json={"email": "victim@example.com", "password": "wrong-password!!"})
        assert r.status_code == 401
    r = client.post("/api/auth/login", json={"email": "victim@example.com", "password": "correct-horse-battery"})
    assert r.status_code == 429  # blocked even with the right password until the window passes
    # Other accounts are unaffected
    register(client, email="other@example.com")
    ok = client.post("/api/auth/login", json={"email": "other@example.com", "password": "correct-horse-battery"})
    assert ok.status_code == 200
