"""Team members, roles, invitations and conversation assignment."""

from uuid import UUID

from tests.conftest import register


def invite(client, owner, email, role="member", headers=None):
    r = client.post(f"{owner['base']}/invitations", json={"email": email, "role": role}, headers=headers or owner["headers"])
    return r


def token_of(inv_json):
    return inv_json["invite_url"].rsplit("/invite/", 1)[1]


def join(client, owner, email, role="member", name="Team Mate"):
    inv = invite(client, owner, email, role)
    assert inv.status_code == 201, inv.text
    headers, user = register(client, email=email, name=name)
    r = client.post(f"/api/invitations/{token_of(inv.json())}/accept", headers=headers)
    assert r.status_code == 200, r.text
    return headers, user


def members(client, owner, headers=None):
    return client.get(f"{owner['base']}/members", headers=headers or owner["headers"]).json()


def test_invite_preview_accept_flow(client, owner):
    r = invite(client, owner, "Jane@Example.com", "admin")
    assert r.status_code == 201
    inv = r.json()
    assert inv["email"] == "jane@example.com" and inv["role"] == "admin" and inv["invite_url"].startswith("http")
    token = token_of(inv)

    # Unauthenticated preview
    p = client.get(f"/api/invitations/{token}").json()
    assert p["workspace_name"] == "Nairobi Threads" and p["email"] == "jane@example.com" and p["invited_by"] == "Test Owner"
    # Pending list hides the token / url
    pending = client.get(f"{owner['base']}/invitations", headers=owner["headers"]).json()
    assert len(pending) == 1 and pending[0]["invite_url"] is None

    headers, _ = register(client, email="jane@example.com", name="Jane")
    assert client.post(f"/api/invitations/{token}/accept", headers=headers).json()["role"] == "admin"
    assert any(w["name"] == "Nairobi Threads" and w["role"] == "admin" for w in client.get("/api/workspaces", headers=headers).json())
    assert [m["role"] for m in members(client, owner)] == ["owner", "admin"]

    # Single use
    assert client.post(f"/api/invitations/{token}/accept", headers=headers).status_code == 404
    assert client.get(f"/api/invitations/{token}").status_code == 404
    assert client.get(f"{owner['base']}/invitations", headers=owner["headers"]).json() == []


def test_accept_requires_matching_email_and_auth(client, owner):
    token = token_of(invite(client, owner, "right@example.com").json())
    assert client.post(f"/api/invitations/{token}/accept").status_code == 401
    wrong, _ = register(client, email="wrong@example.com")
    assert client.post(f"/api/invitations/{token}/accept", headers=wrong).status_code == 403
    assert client.get(f"{owner['base']}", headers=wrong).status_code == 404  # still not a member


def test_invalid_revoked_and_expired_tokens(client, owner, db):
    assert client.get("/api/invitations/not-a-real-token").status_code == 404
    inv = invite(client, owner, "rev@example.com").json()
    assert client.delete(f"{owner['base']}/invitations/{inv['id']}", headers=owner["headers"]).status_code == 204
    assert client.get(f"/api/invitations/{token_of(inv)}").status_code == 404

    # Expired
    from datetime import timedelta

    from app.models import Invitation
    from app.models._common import utcnow

    inv2 = invite(client, owner, "exp@example.com").json()
    s = db()
    row = s.get(Invitation, UUID(inv2["id"]))
    row.expires_at = utcnow() - timedelta(minutes=1)
    s.commit()
    s.close()
    assert client.get(f"/api/invitations/{token_of(inv2)}").status_code == 404


def test_token_is_stored_hashed(client, owner, db):
    from sqlalchemy import select

    from app.models import Invitation

    token = token_of(invite(client, owner, "hash@example.com").json())
    s = db()
    stored = s.scalars(select(Invitation.token_hash)).all()
    s.close()
    assert token not in stored and len(stored[0]) == 64


def test_reinvite_replaces_pending_and_member_cannot_be_reinvited(client, owner):
    first = token_of(invite(client, owner, "re@example.com").json())
    second = token_of(invite(client, owner, "re@example.com").json())
    assert client.get(f"/api/invitations/{first}").status_code == 404
    assert client.get(f"/api/invitations/{second}").status_code == 200
    join(client, owner, "mate@example.com")
    assert invite(client, owner, "MATE@example.com").status_code == 409
    assert invite(client, owner, owner["user"]["email"]).status_code == 409


def test_role_rules(client, owner):
    admin_h, _ = join(client, owner, "admin@example.com", "admin", "Admin A")
    member_h, _ = join(client, owner, "member@example.com", "member", "Member M")

    # Owner can't be invited; admins can't invite admins; members can't invite at all
    assert invite(client, owner, "x@example.com", "owner").status_code == 422
    assert invite(client, owner, "y@example.com", "admin", headers=admin_h).status_code == 403
    assert invite(client, owner, "z@example.com", "member", headers=admin_h).status_code == 201
    assert invite(client, owner, "w@example.com", "member", headers=member_h).status_code == 403
    assert client.get(f"{owner['base']}/invitations", headers=member_h).status_code == 403

    # Everyone can view the member list
    assert len(members(client, owner, member_h)) == 3

    ms = {m["email"]: m for m in members(client, owner)}
    # Only owner changes roles; owner's role is fixed
    assert client.patch(f"{owner['base']}/members/{ms['member@example.com']['id']}", json={"role": "admin"}, headers=admin_h).status_code == 403
    assert client.patch(f"{owner['base']}/members/{ms[owner['user']['email']]['id']}", json={"role": "admin"}, headers=owner["headers"]).status_code == 409
    r = client.patch(f"{owner['base']}/members/{ms['member@example.com']['id']}", json={"role": "admin"}, headers=owner["headers"])
    assert r.json()["role"] == "admin"
    client.patch(f"{owner['base']}/members/{ms['member@example.com']['id']}", json={"role": "member"}, headers=owner["headers"])

    # Removal: admins can remove members, not admins or the owner; members can leave
    assert client.delete(f"{owner['base']}/members/{ms[owner['user']['email']]['id']}", headers=admin_h).status_code == 409
    assert client.delete(f"{owner['base']}/members/{ms['admin@example.com']['id']}", headers=member_h).status_code == 403
    assert client.delete(f"{owner['base']}/members/{ms['member@example.com']['id']}", headers=member_h).status_code == 204
    assert client.get(f"{owner['base']}", headers=member_h).status_code == 404

    # Assistant settings need admin+; deleting the workspace needs owner.
    m2_h, _ = join(client, owner, "member2@example.com")
    assert client.patch(f"{owner['base']}/assistant", json={"tone": "concise"}, headers=m2_h).status_code == 403
    assert client.patch(f"{owner['base']}/assistant", json={"tone": "concise"}, headers=admin_h).status_code == 200
    assert client.delete(f"{owner['base']}", headers=admin_h).status_code == 403


def test_members_of_other_workspaces_cannot_see_team(client, owner):
    outsider, _ = register(client)
    assert client.get(f"{owner['base']}/members", headers=outsider).status_code == 404
    assert client.post(f"{owner['base']}/invitations", json={"email": "a@example.com"}, headers=outsider).status_code == 404


def test_assignment(client, owner):
    mate_h, mate = join(client, owner, "agent@example.com", name="Agent K")
    base, h = owner["base"], owner["headers"]
    conv = client.post(f"{base}/conversations/simulate", json={"content": "hello"}, headers=h).json()["conversation"]
    cid = conv["id"]

    d = client.patch(f"{base}/conversations/{cid}", json={"assignee_id": mate["id"]}, headers=h).json()
    assert d["assignee"] == {"id": mate["id"], "full_name": "Agent K"}
    assert any("assigned the conversation to Agent K" in m["content"] for m in d["messages"])
    assert [c["id"] for c in client.get(f"{base}/conversations?view=mine", headers=mate_h).json()] == [cid]
    assert client.get(f"{base}/conversations?view=mine", headers=h).json() == []
    notes = client.get(f"{base}/notifications", headers=mate_h).json()
    assert notes[0]["type"] == "assignment"

    # Non-member can't be assigned
    outsider_h, outsider = register(client)
    r = client.patch(f"{base}/conversations/{cid}", json={"assignee_id": outsider["id"]}, headers=h)
    assert r.status_code == 422

    # Other fields don't unassign; explicit null does
    d = client.patch(f"{base}/conversations/{cid}", json={"status": "pending"}, headers=h).json()
    assert d["assignee_id"] == mate["id"]
    d = client.patch(f"{base}/conversations/{cid}", json={"assignee_id": None}, headers=h).json()
    assert d["assignee"] is None

    # Removing a member unassigns their conversations
    client.patch(f"{base}/conversations/{cid}", json={"assignee_id": mate["id"]}, headers=h)
    mid = next(m["id"] for m in members(client, owner) if m["email"] == "agent@example.com")
    client.delete(f"{base}/members/{mid}", headers=h)
    assert client.get(f"{base}/conversations/{cid}", headers=h).json()["assignee_id"] is None
