from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables / backend/.env."""

    DATABASE_URL: str

    # Auth
    JWT_SECRET: str = Field(
        default="dev-only-insecure-secret-change-me",
        description="Secret used to sign access tokens. MUST be overridden outside development.",
    )
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 12

    # Comma separated list of allowed frontend origins
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    # AI provider: "local" (deterministic, catalogue-grounded, free) or "gemini"
    AI_PROVIDER: str = "local"
    GEMINI_API_KEY: str | None = None
    GEMINI_MODEL: str = "gemini-2.5-flash"

    ENVIRONMENT: str = "development"

    # --- WhatsApp Cloud API (Meta). Off unless explicitly enabled and configured. ---
    WHATSAPP_ENABLED: bool = False
    WHATSAPP_ACCESS_TOKEN: str | None = None  # system-user token; never stored in the database
    WHATSAPP_APP_SECRET: str | None = None  # verifies X-Hub-Signature-256 on webhooks
    WHATSAPP_VERIFY_TOKEN: str | None = None  # echoed check during webhook setup
    # Comma-separated phone-number IDs that businesses may connect (prevents claiming numbers you don't own).
    WHATSAPP_PHONE_NUMBER_IDS: str = ""
    WHATSAPP_GRAPH_VERSION: str = "v27.0"
    WHATSAPP_API_BASE: str = "https://graph.facebook.com"

    # Background jobs (daily summaries). Disabled in tests.
    SCHEDULER_ENABLED: bool = True
    SCHEDULER_INTERVAL_SECONDS: int = 600

    # Public URL where this backend is reachable by website visitors (used in widget embed snippets).
    PUBLIC_BASE_URL: str = "http://127.0.0.1:8000"
    # Where the dashboard is served (used to build invitation links).
    FRONTEND_BASE_URL: str = "http://localhost:5173"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
