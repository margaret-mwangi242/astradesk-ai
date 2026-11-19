from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import assistant, auth, channels, conversations, events, insights, products, team, widget, workspaces
from app.core import events as _events  # noqa: F401  (registers ORM event hooks)
from app.core.config import settings

if settings.ENVIRONMENT != "development" and settings.JWT_SECRET.startswith("dev-only"):
    raise RuntimeError("JWT_SECRET must be set to a strong random value outside development")

app = FastAPI(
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

for r in (auth, workspaces, products, assistant, channels, conversations, insights):
    app.include_router(r.router, prefix="/api")
app.include_router(team.router)
app.include_router(events.router)
app.include_router(widget.api)
app.include_router(widget.assets)


@app.get("/")
def home():
    return {"message": "Welcome to AstraDesk AI", "status": "running", "platform": "AI Virtual Assistant SaaS"}


@app.get("/health")
def health_check():
    return {"status": "healthy", "service": "AstraDesk Backend"}
