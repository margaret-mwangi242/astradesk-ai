"""Live update events: ORM hooks, stream auth and an end-to-end stream read."""

import json

import pytest

from app.api.routes import events as events_route
from app.core.events import bus
from tests.conftest import add_product, register


@pytest.fixture()
def captured():
    seen: list[tuple[str, dict]] = []
    fn = lambda key, payload: seen.append((key, payload))  # noqa: E731
    bus.listeners.append(fn)
    yield seen
    bus.listeners.remove(fn)


def test_commit_publishes_hints_for_dashboard_and_visitor(client, owner, captured):
    ws = owner["ws"]["id"]
    r = client.post(f"{owner['base']}/conversations/simulate", json={"content": "hello"}, headers=owner["headers"])
    cid = r.json()["conversation"]["id"]
    assert (f"ws:{ws}", {"type": "conversation.updated", "conversation_id": cid}) in captured
    assert (f"conv:{cid}", {"type": "message"}) in captured
    # Hints carry no message content
    assert all(set(p) <= {"type", "conversation_id"} for _, p in captured)


def test_private_note_not_signalled_to_visitor(client, owner, captured):
    cid = client.post(f"{owner['base']}/conversations/simulate", json={"content": "hello"}, headers=owner["headers"]).json()["conversation"]["id"]
    captured.clear()
    client.post(f"{owner['base']}/conversations/{cid}/messages", json={"content": "secret", "is_private": True}, headers=owner["headers"])
    keys = {k for k, _ in captured}
    assert f"ws:{owner['ws']['id']}" in keys
    assert f"conv:{cid}" not in keys


def test_handover_publishes_notification_event(client, owner, captured):
    client.post(f"{owner['base']}/conversations/simulate", json={"content": "I need a human"}, headers=owner["headers"])
    assert (f"ws:{owner['ws']['id']}", {"type": "notification.created"}) in captured


def test_rollback_publishes_nothing(db, captured):
    from app.models import Notification, Workspace

    s = db()
    ws = Workspace(name="Tmp", country="KE")
    s.add(ws)
    s.flush()
    s.add(Notification(workspace_id=ws.id, type="info", title="x"))
    s.flush()
    s.rollback()
    s.close()
    assert captured == []


def test_stream_auth(client, owner):
    url = f"{owner['base']}/events"
    assert client.get(url).status_code == 401
    assert client.get(url, headers={"Authorization": "Bearer junk"}).status_code == 401
    outsider, _ = register(client)
    assert client.get(url, headers=outsider).status_code == 404
    assert client.get("/api/public/widget/wdg_x/events").status_code == 401
    assert client.get("/api/public/widget/wdg_x/events", headers={"X-Widget-Session": owner["headers"]["Authorization"][7:]}).status_code == 401


def _read_events(lines, want: str, limit: int = 50):
    name = None
    for line in lines:
        if line.startswith("event: "):
            name = line[7:]
        elif line.startswith("data: ") and name:
            yield name, json.loads(line[6:])
            if name == want:
                return
        limit -= 1
        if limit <= 0:
            return


def test_dashboard_stream_delivers_event(client, owner, monkeypatch):
    monkeypatch.setattr(events_route, "HEARTBEAT_SECONDS", 0.2)
    monkeypatch.setattr(events_route, "MAX_STREAM_SECONDS", 3)
    add_product(client, owner, "Black Jeans", 1500, [("Black", "28", 3)])
    with client.stream("GET", f"{owner['base']}/events", headers=owner["headers"]) as resp:
        assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/event-stream")
        lines = resp.iter_lines()
        assert next(lines) == "event: ready"
        r = client.post(f"{owner['base']}/conversations/simulate", json={"content": "black jeans 28?"}, headers=owner["headers"])
        cid = r.json()["conversation"]["id"]
        got = list(_read_events(lines, "conversation.updated"))
    assert ("conversation.updated", {"type": "conversation.updated", "conversation_id": cid}) in got


def test_widget_stream_delivers_agent_reply_hint(client, owner, monkeypatch):
    monkeypatch.setattr(events_route, "HEARTBEAT_SECONDS", 0.2)
    monkeypatch.setattr(events_route, "MAX_STREAM_SECONDS", 3)
    ch = client.post(f"{owner['base']}/channels", json={"type": "website", "name": "Site"}, headers=owner["headers"]).json()
    api = f"/api/public/widget/{ch['public_token']}"
    sess = {"X-Widget-Session": client.post(f"{api}/sessions", json={}).json()["session_token"]}
    client.post(f"{api}/messages", json={"content": "hi"}, headers=sess)
    cid = client.get(f"{owner['base']}/conversations", headers=owner["headers"]).json()[0]["id"]
    with client.stream("GET", f"{api}/events", headers=sess) as resp:
        assert resp.status_code == 200
        lines = resp.iter_lines()
        assert next(lines) == "event: ready"
        client.post(f"{owner['base']}/conversations/{cid}/messages", json={"content": "Hi from the team"}, headers=owner["headers"])
        got = list(_read_events(lines, "message"))
    assert ("message", {"type": "message"}) in got
