from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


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


class WorkspaceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    timezone: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=2000)


class WorkspaceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    country: str
    currency: str
    timezone: str
    description: str
    created_at: datetime
    role: str | None = None
