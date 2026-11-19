from datetime import datetime
from functools import lru_cache
from uuid import UUID
from zoneinfo import available_timezones

from pydantic import BaseModel, ConfigDict, Field, field_validator


@lru_cache(maxsize=1)
def _timezones() -> frozenset[str]:
    return frozenset(available_timezones()) | {"UTC"}


def validate_timezone(v: str) -> str:
    v = v.strip()
    if v not in _timezones():
        raise ValueError("unknown timezone; use an IANA name such as Africa/Nairobi")
    return v


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    country: str = Field(min_length=2, max_length=2, description="ISO 3166-1 alpha-2, e.g. KE")
    currency: str = Field(default="USD", min_length=3, max_length=3, description="ISO 4217, e.g. KES")
    timezone: str = Field(default="UTC", max_length=100)
    description: str = Field(default="", max_length=2000)

    @field_validator("country", "currency")
    @classmethod
    def upper(cls, v: str) -> str:
        if not v.isalpha():
            raise ValueError("must contain letters only")
        return v.upper()

    @field_validator("timezone")
    @classmethod
    def tz(cls, v: str) -> str:
        return validate_timezone(v)


class WorkspaceUpdate(BaseModel):
    """Editable business settings. Country and currency are fixed after creation."""

    name: str | None = Field(default=None, min_length=2, max_length=200)
    timezone: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=2000)
    daily_summary_enabled: bool | None = None
    weekly_report_enabled: bool | None = None

    @field_validator("timezone")
    @classmethod
    def tz(cls, v: str | None) -> str | None:
        return None if v is None else validate_timezone(v)


class WorkspaceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    country: str
    currency: str
    timezone: str
    description: str
    daily_summary_enabled: bool
    weekly_report_enabled: bool
    created_at: datetime
    role: str | None = None
