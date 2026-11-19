from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings  # re-exported for alembic/env.py

engine = create_engine(settings.DATABASE_URL, pool_pre_ping=True)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_session_factory():
    """For long-lived endpoints (SSE) that must not hold a session for their whole lifetime."""
    return SessionLocal
