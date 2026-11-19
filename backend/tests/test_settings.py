"""Per-business settings: profile, timezone validation, report toggles and permissions."""

from datetime import datetime, timedelta, timezone
from uuid import UUID

from app.models import Workspace
from app.services import summaries as svc
from tests.conftest import make_workspace, register
from tests.test_team import join


def test_defaults_and_update(client, owner):
    ws = client.get(owner["base"], headers=owner["headers"]).json()
    assert ws["daily_summary_enabled"] is True and ws["weekly_report_enabled"] is True
    r = client.patch(
        owner["base"],
        json={"name": "Nairobi Threads Ltd", "description": "Clothes", "timezone": "Africa/Nairobi",
              "daily_summary_enabled": False, "weekly_report_enabled": False},
        headers=owner["headers"],
    ).json()
    assert r["name"] == "Nairobi Threads Ltd" and r["timezone"] == "Africa/Nairobi"
    assert r["daily_summary_enabled"] is False and r["weekly_report_enabled"] is False
    # Partial update leaves other fields alone
    r = client.patch(owner["base"], json={"weekly_report_enabled": True}, headers=owner["headers"]).json()
    assert r["weekly_report_enabled"] is True and r["daily_summary_enabled"] is False and r["name"] == "Nairobi Threads Ltd"


def test_country_and_currency_are_fixed(client, owner):
    r = client.patch(owner["base"], json={"currency": "USD", "country": "US"}, headers=owner["headers"]).json()
    assert r["currency"] == "KES" and r["country"] == "KE"


def test_timezone_validation(client, owner):
    assert client.patch(owner["base"], json={"timezone": "Mars/Olympus"}, headers=owner["headers"]).status_code == 422
    assert client.patch(owner["base"], json={"timezone": "Africa/Lagos"}, headers=owner["headers"]).status_code == 200
    h, _ = register(client)
    bad = client.post("/api/workspaces", json={"name": "Shop", "country": "KE", "timezone": "Nowhere"}, headers=h)
    assert bad.status_code == 422
    assert make_workspace(client, h)["timezone"] == "UTC"


def test_permissions(client, owner):
    member_h, _ = join(client, owner, "member-s@example.com")
    admin_h, _ = join(client, owner, "admin-s@example.com", "admin")
    assert client.get(owner["base"], headers=member_h).json()["daily_summary_enabled"] is True  # can read
    assert client.patch(owner["base"], json={"daily_summary_enabled": False}, headers=member_h).status_code == 403
    assert client.patch(owner["base"], json={"daily_summary_enabled": False}, headers=admin_h).status_code == 200
    outsider, _ = register(client)
    assert client.patch(owner["base"], json={"name": "Hacked"}, headers=outsider).status_code == 404


def _clock(ws):
    """Next Monday 10:00 local: one day and one week have finished since the workspace was created."""
    tz = svc.workspace_tz(ws)
    monday = svc.week_start(svc.local_today(ws)) + timedelta(days=7)
    return (datetime.combine(monday, datetime.min.time(), tzinfo=tz) + timedelta(hours=10)).astimezone(timezone.utc)


def test_scheduler_respects_toggles(client, owner, db):
    ws_id = UUID(owner["ws"]["id"])
    client.patch(owner["base"], json={"daily_summary_enabled": False, "weekly_report_enabled": False}, headers=owner["headers"])
    s = db()
    ws = s.get(Workspace, ws_id)
    now = _clock(ws)
    assert svc.store_missing_summaries(s, ws, now=now) == {"day": [], "week": []}
    s.close()
    notes = client.get(f"{owner['base']}/notifications", headers=owner["headers"]).json()
    assert not [n for n in notes if n["type"] in ("daily_summary", "weekly_report")]

    # Weekly only
    client.patch(owner["base"], json={"weekly_report_enabled": True}, headers=owner["headers"])
    s = db()
    created = svc.store_missing_summaries(s, s.get(Workspace, ws_id), now=now)
    s.close()
    assert created["day"] == [] and len(created["week"]) == 1

    # Re-enabling daily catches up within the backfill window
    client.patch(owner["base"], json={"daily_summary_enabled": True}, headers=owner["headers"])
    s = db()
    created = svc.store_missing_summaries(s, s.get(Workspace, ws_id), now=now)
    s.close()
    assert len(created["day"]) >= 1 and created["week"] == []

    # Live views work regardless of the toggles
    client.patch(owner["base"], json={"daily_summary_enabled": False}, headers=owner["headers"])
    assert client.get(f"{owner['base']}/summaries/today", headers=owner["headers"]).status_code == 200
