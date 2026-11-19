"""Test fixtures.

Tests run against the real PostgreSQL server configured in DATABASE_URL but in
an isolated schema (TEST_SCHEMA, default "astradesk_test") that is dropped and
recreated per test session, so development data is never touched.
"""

import os
import uuid

# Must be set before the app/settings are imported: no background jobs against the dev DB.
os.environ["SCHEDULER_ENABLED"] = "false"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.db.base import Base
from app.db.session import get_db, get_session_factory
from app.main import app
from app import models as _models  # noqa: F401  (register models)

TEST_SCHEMA = os.environ.get("TEST_SCHEMA", "astradesk_test")
assert TEST_SCHEMA.isidentifier()


@pytest.fixture(scope="session")
def engine():
    admin = create_engine(settings.DATABASE_URL)
    with admin.begin() as c:
        c.execute(text(f'DROP SCHEMA IF EXISTS "{TEST_SCHEMA}" CASCADE'))
        c.execute(text(f'CREATE SCHEMA "{TEST_SCHEMA}"'))
    admin.dispose()
    eng = create_engine(settings.DATABASE_URL, connect_args={"options": f"-csearch_path={TEST_SCHEMA}"})
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()
    admin = create_engine(settings.DATABASE_URL)
    with admin.begin() as c:
        c.execute(text(f'DROP SCHEMA IF EXISTS "{TEST_SCHEMA}" CASCADE'))
    admin.dispose()


@pytest.fixture()
def db(engine):
    Session = sessionmaker(bind=engine, autoflush=False)
    yield Session
    # Clean all tables between tests.
    with engine.begin() as c:
        names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
        c.execute(text(f"TRUNCATE {names} CASCADE"))


@pytest.fixture()
def client(db):
    def override():
        s = db()
        try:
            yield s
        finally:
            s.close()

    from app.core.ratelimit import reset_all

    reset_all()
    app.dependency_overrides[get_db] = override
    app.dependency_overrides[get_session_factory] = lambda: db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def register(client, email=None, name="Test Owner", password="correct-horse-battery"):
    email = email or f"user-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/api/auth/register", json={"full_name": name, "email": email, "password": password})
    assert r.status_code == 201, r.text
    token = r.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}, r.json()["user"]


def make_workspace(client, headers, name="Nairobi Threads", currency="KES"):
    r = client.post("/api/workspaces", json={"name": name, "country": "KE", "currency": currency}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture()
def owner(client):
    headers, user = register(client)
    ws = make_workspace(client, headers)
    return {"headers": headers, "user": user, "ws": ws, "base": f"/api/workspaces/{ws['id']}"}


def add_product(client, owner, name, price, variants, category="", status="approved", tags=None, description="x", images=None):
    r = client.post(
        f"{owner['base']}/products",
        json={
            "name": name,
            "price": str(price),
            "category": category,
            "status": status,
            "tags": tags or [],
            "description": description,
            "image_urls": images or [],
            "variants": [{"color": c, "size": s, "stock_quantity": q} for c, s, q in variants],
        },
        headers=owner["headers"],
    )
    assert r.status_code == 201, r.text
    return r.json()
