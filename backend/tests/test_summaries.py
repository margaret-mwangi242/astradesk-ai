"""Daily summaries: numbers, highlights, day boundaries, snapshots and scheduling."""

from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import update

from app.models import Conversation, DailySummary, Message, Notification, ProductInquiry, Workspace
from app.models._common import utcnow
from app.services import summaries as svc
from tests.conftest import add_product, make_workspace, register


def seed_day(client, owner):
    add_product(client, owner, "Black Jeans", 1500, [("Black", "28", 3)], category="Jeans", tags=["jeans"])
    add_product(client, owner, "Leather Handbag", 3500, [("Brown", None, 0)], category="Bags", tags=["handbag"])
    sim = lambda text: client.post(f"{owner['base']}/conversations/simulate", json={"content": text}, headers=owner["headers"])  # noqa: E731
    sim("black jeans size 28?")
    sim("Do you have the leather handbag?")
    sim("Do you have the leather handbag please")
    sim("I want to talk to a human")
    sim("Do you sell purple sneakers?")


def shift_activity(db, ws_id, delta: timedelta, workspace_created_delta: timedelta | None = None):
    s = db()
    for model in (Conversation, Message, Notification, ProductInquiry):
        s.execute(update(model).where(model.workspace_id == ws_id).values(created_at=model.created_at - delta))
    s.execute(
        update(Conversation).where(Conversation.workspace_id == ws_id).values(
            first_response_at=Conversation.first_response_at - delta, last_message_at=Conversation.last_message_at - delta)
    )
    if workspace_created_delta:
        s.execute(update(Workspace).where(Workspace.id == ws_id).values(created_at=Workspace.created_at - workspace_created_delta))
    s.commit()
    s.close()


def test_day_bounds_use_workspace_timezone(db):
    ws = Workspace(name="x", country="KE", timezone="Africa/Nairobi")
    start, end = svc.day_bounds(ws, date(2026, 11, 18))
    assert start == datetime(2026, 11, 17, 21, 0, tzinfo=timezone.utc)
    assert end - start == timedelta(days=1)
    bad = Workspace(name="y", country="KE", timezone="Not/AZone")
    assert str(svc.workspace_tz(bad)) == "UTC"


def test_today_so_far_numbers_and_highlights(client, owner):
    seed_day(client, owner)
    d = client.get(f"{owner['base']}/summaries/today", headers=owner["headers"]).json()
    assert d["snapshot"] is False and d["partial"] is True
    assert d["new_conversations"] == 5
    assert d["customer_messages"] == 5 and d["ai_replies"] == 5 and d["team_replies"] == 0
    assert d["handovers"] == 2  # "human" + "purple sneakers" (unknown -> handover)
    assert d["ai_only_conversations"] == 3 and d["ai_only_rate"] == 0.6
    assert d["out_of_stock_demand"] == [{"name": "Leather Handbag", "count": 2}]
    assert d["top_requested_products"][0] == {"name": "Leather Handbag", "count": 2}
    assert any("sneakers" in u for u in d["unmatched_requests"])
    assert d["waiting_for_human_now"] == 2
    text = " ".join(d["highlights"])
    assert "5 new conversations" in text
    assert "handled 3 of 5 on its own (60%)" in text
    assert "2 customers asked for Leather Handbag, which is out of stock: consider restocking." in text
    assert "still waiting for a human reply" in text


def test_empty_day(client, owner):
    d = client.get(f"{owner['base']}/summaries/today", headers=owner["headers"]).json()
    assert d["new_conversations"] == 0 and d["highlights"] == ["No customer messages this day."]


def test_scheduler_snapshots_finished_days_once(client, owner, db):
    seed_day(client, owner)
    ws_id = UUID(owner["ws"]["id"])
    shift_activity(db, ws_id, timedelta(days=1), workspace_created_delta=timedelta(days=3))

    s = db()
    ws = s.get(Workspace, ws_id)
    created = svc.store_missing_summaries(s, ws)["day"]
    yesterday = svc.local_today(ws) - timedelta(days=1)
    s.close()
    assert created[-1] == yesterday and len(created) == 3  # backfilled from workspace creation day

    s = db()
    assert svc.store_missing_summaries(s, s.get(Workspace, ws_id)) == {"day": [], "week": []}  # idempotent
    s.close()

    listed = client.get(f"{owner['base']}/summaries", headers=owner["headers"]).json()
    assert [x["day"] for x in listed][0] == yesterday.isoformat()
    y = client.get(f"{owner['base']}/summaries/{yesterday.isoformat()}", headers=owner["headers"]).json()
    assert y["snapshot"] is True and y["new_conversations"] == 5 and y["handovers"] == 2
    older = next(x for x in listed if x["day"] != yesterday.isoformat())
    assert older["new_conversations"] == 0 and "waiting_for_human_now" not in older

    # Today has nothing now that activity moved to yesterday; previous-day comparison shows up tomorrow
    assert client.get(f"{owner['base']}/summaries/today", headers=owner["headers"]).json()["new_conversations"] == 0

    notes = client.get(f"{owner['base']}/notifications", headers=owner["headers"]).json()
    ds = [n for n in notes if n["type"] == "daily_summary"]
    assert len(ds) == 1 and "5 new conversations" in ds[0]["body"]


def test_grace_period_after_midnight(db, owner):
    s = db()
    ws = s.get(Workspace, UUID(owner["ws"]["id"]))
    ws.timezone = "Africa/Nairobi"
    ws.created_at = utcnow() - timedelta(days=10)
    s.commit()
    tz = svc.workspace_tz(ws)
    local_today = svc.local_today(ws)
    just_after_midnight = datetime.combine(local_today, datetime.min.time(), tzinfo=tz) + timedelta(minutes=2)
    created = svc.store_missing_summaries(s, ws, now=just_after_midnight.astimezone(timezone.utc))["day"]
    assert created[-1] == local_today - timedelta(days=2)  # yesterday not snapshotted yet
    assert len(created) == svc.MAX_BACKFILL_DAYS
    later = just_after_midnight + timedelta(minutes=10)
    assert svc.store_missing_summaries(s, ws, now=later.astimezone(timezone.utc))["day"] == [local_today - timedelta(days=1)]
    s.close()


def test_run_once_covers_all_workspaces(client, owner, db):
    h2, _ = register(client)
    make_workspace(client, h2, "Second Shop")
    # Fixed clock: Thursday noon UTC, workspaces created Tuesday -> 2 finished days, no finished week.
    now = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)
    s = db()
    s.execute(update(Workspace).values(created_at=datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)))
    s.commit()
    s.close()
    assert svc.run_once(db, now=now) == 4  # 2 workspaces x 2 days
    assert svc.run_once(db, now=now) == 0
    s = db()
    assert s.query(DailySummary).count() == 4
    s.close()


def test_summary_isolation_and_validation(client, owner):
    seed_day(client, owner)
    h2, _ = register(client)
    ws2 = make_workspace(client, h2, "Other")
    other = client.get(f"/api/workspaces/{ws2['id']}/summaries/today", headers=h2).json()
    assert other["new_conversations"] == 0
    assert client.get(f"{owner['base']}/summaries/today", headers=h2).status_code == 404
    assert client.get(f"{owner['base']}/summaries", headers=h2).status_code == 404
    assert client.get(f"{owner['base']}/summaries/not-a-date", headers=owner["headers"]).status_code == 422
    future = (date.today() + timedelta(days=3)).isoformat()
    assert client.get(f"{owner['base']}/summaries/{future}", headers=owner["headers"]).status_code == 422


# --------------------------------------------------------------------------- weekly


def test_week_start():
    assert svc.week_start(date(2026, 11, 19)) == date(2026, 11, 16)  # Thursday -> Monday
    assert svc.week_start(date(2026, 11, 16)) == date(2026, 11, 16)
    assert svc.week_start(date(2026, 11, 22)) == date(2026, 11, 16)  # Sunday


def test_current_week_live(client, owner):
    seed_day(client, owner)
    w = client.get(f"{owner['base']}/summaries/week/current", headers=owner["headers"]).json()
    assert w["period"] == "week" and w["partial"] is True and w["snapshot"] is False
    assert len(w["daily_breakdown"]) == 7 and sum(d["new_conversations"] for d in w["daily_breakdown"]) == 5
    assert date.fromisoformat(w["day"]).weekday() == 0
    assert w["end_day"] == (date.fromisoformat(w["day"]) + timedelta(days=6)).isoformat()
    text = " ".join(w["highlights"])
    assert "Busiest day:" in text and "Most asked-about product: Leather Handbag (2 requests)" in text


def test_weekly_snapshot_after_week_ends(client, owner, db):
    seed_day(client, owner)
    ws_id = UUID(owner["ws"]["id"])
    s = db()
    ws = s.get(Workspace, ws_id)
    tz = svc.workspace_tz(ws)
    today = svc.local_today(ws)
    this_week = svc.week_start(today)
    # Pretend it's next Monday 10:00 local: the week containing today's activity has finished.
    next_monday = datetime.combine(this_week + timedelta(days=7), datetime.min.time(), tzinfo=tz) + timedelta(hours=10)
    created = svc.store_missing_summaries(s, ws, now=next_monday.astimezone(timezone.utc))
    s.close()
    assert created["week"] == [this_week]  # nothing before the workspace's first week

    listed = client.get(f"{owner['base']}/summaries", params={"period": "week"}, headers=owner["headers"]).json()
    assert len(listed) == 1 and listed[0]["snapshot"] is True and listed[0]["period"] == "week"
    assert listed[0]["new_conversations"] == 5 and listed[0]["busiest_day"] == today.isoformat()
    # Daily list is unaffected by weekly rows
    assert all(x["period"] == "day" for x in client.get(f"{owner['base']}/summaries", headers=owner["headers"]).json())

    notes = [n for n in client.get(f"{owner['base']}/notifications", headers=owner["headers"]).json() if n["type"] == "weekly_report"]
    assert len(notes) == 1 and notes[0]["title"].startswith("Weekly report for")

    s = db()
    again = svc.store_missing_summaries(s, s.get(Workspace, ws_id), now=next_monday.astimezone(timezone.utc))
    s.close()
    assert again["week"] == []


def test_weekly_grace_and_backfill(db, owner):
    s = db()
    ws = s.get(Workspace, UUID(owner["ws"]["id"]))
    ws.timezone = "Africa/Nairobi"
    ws.created_at = utcnow() - timedelta(days=60)
    s.commit()
    tz = svc.workspace_tz(ws)
    monday = svc.week_start(svc.local_today(ws))
    just_after = datetime.combine(monday, datetime.min.time(), tzinfo=tz) + timedelta(minutes=2)
    weeks = svc.store_missing_periods(s, ws, "week", now=just_after.astimezone(timezone.utc))
    assert weeks[-1] == monday - timedelta(days=14)  # last week not snapshotted during the grace period
    assert len(weeks) == svc.MAX_BACKFILL_WEEKS
    s.rollback()
    s.close()


def test_previous_week_comparison(client, owner, db):
    seed_day(client, owner)
    ws_id = UUID(owner["ws"]["id"])
    # Move 2 of the 5 conversations into last week.
    s = db()
    ids = [c.id for c in s.query(Conversation).filter(Conversation.workspace_id == ws_id).order_by(Conversation.created_at).limit(2)]
    s.execute(update(Conversation).where(Conversation.id.in_(ids)).values(created_at=Conversation.created_at - timedelta(days=7)))
    s.commit()
    s.close()
    w = client.get(f"{owner['base']}/summaries/week/current", headers=owner["headers"]).json()
    assert w["new_conversations"] == 3 and w["previous_period_new_conversations"] == 2
    assert "3 new conversations (+50% vs the previous week)." in w["highlights"]


def test_week_validation(client, owner):
    h = owner["headers"]
    current = client.get(f"{owner['base']}/summaries/week/current", headers=h).json()["day"]
    tuesday = (date.fromisoformat(current) + timedelta(days=1)).isoformat()
    assert client.get(f"{owner['base']}/summaries/week/{tuesday}", headers=h).status_code == 422
    future = (date.fromisoformat(current) + timedelta(days=7)).isoformat()
    assert client.get(f"{owner['base']}/summaries/week/{future}", headers=h).status_code == 422
    assert client.get(f"{owner['base']}/summaries/week/nope", headers=h).status_code == 422
    assert client.get(f"{owner['base']}/summaries", params={"period": "month"}, headers=h).status_code == 422
    outsider, _ = register(client)
    assert client.get(f"{owner['base']}/summaries/week/current", headers=outsider).status_code == 404
