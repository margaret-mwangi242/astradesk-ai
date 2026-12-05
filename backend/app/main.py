import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import (
    assistant,
    auth,
    channels,
    conversations,
    events,
    insights,
    products,
    suggestions,
    summaries,
    team,
    wa_templates,
    webhooks,
    widget,
    workspaces,
)
from app.core import events as _events  # noqa: F401  (registers ORM event hooks)
from app.core.config import settings

if settings.ENVIRONMENT != "development" and settings.JWT_SECRET.startswith("dev-only"):
    raise RuntimeError("JWT_SECRET must be set to a strong random value outside development")

log = logging.getLogger("astradesk.scheduler")


async def _scheduler_loop():
    from app.db.session import SessionLocal
    from app.services.summaries import run_once

    while True:
        try:
            created = await run_in_threadpool(run_once, SessionLocal)
            if created:
                log.info("stored %s daily summaries", created)
        except Exception:
            log.exception("scheduler run failed")
        await asyncio.sleep(settings.SCHEDULER_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    task = asyncio.create_task(_scheduler_loop()) if settings.SCHEDULER_ENABLED else None
    try:
        yield
    finally:
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


app = FastAPI(
    lifespan=lifespan,
    title="AstraDesk AI",
    description="AI-powered customer service platform for businesses",
    version="0.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

for r in (auth, workspaces, suggestions, products, assistant, channels, conversations, insights, summaries):
    app.include_router(r.router, prefix="/api")
app.include_router(team.router)
app.include_router(webhooks.router)
app.include_router(wa_templates.router)
app.include_router(events.router)
app.include_router(widget.api)
app.include_router(widget.assets)


@app.get("/")
def home():
    return {"message": "Welcome to AstraDesk AI", "status": "running", "platform": "AI Virtual Assistant SaaS"}


@app.get("/health")
def health_check():
    return {"status": "healthy", "service": "AstraDesk Backend"}
