from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

ProductStatus = Literal["draft", "approved", "archived"]


class VariantIn(BaseModel):
    id: UUID | None = None
    sku: str | None = Field(default=None, max_length=100)
    color: str | None = Field(default=None, max_length=50)
    size: str | None = Field(default=None, max_length=30)
    stock_quantity: int = Field(default=0, ge=0, le=1_000_000)
    price_override: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)


class VariantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    sku: str | None
    color: str | None
    size: str | None
    stock_quantity: int
    price_override: Decimal | None


class ProductCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    category: str = Field(default="", max_length=100)
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    image_urls: list[str] = Field(default_factory=list, max_length=20)
    tags: list[str] = Field(default_factory=list, max_length=50)
    status: ProductStatus = "draft"
    variants: list[VariantIn] = Field(default_factory=list, max_length=200)


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    category: str | None = Field(default=None, max_length=100)
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    image_urls: list[str] | None = Field(default=None, max_length=20)
    tags: list[str] | None = Field(default=None, max_length=50)
    status: ProductStatus | None = None
    # When provided, replaces the full variant list.
    variants: list[VariantIn] | None = Field(default=None, max_length=200)


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workspace_id: UUID
    name: str
    description: str
    category: str
    price: Decimal
    currency: str
    image_urls: list[str]
    tags: list[str]
    status: str
    source: str
    created_at: datetime
    updated_at: datetime | None
    variants: list[VariantOut]
    missing_fields: list[str] = []
    total_stock: int = 0
