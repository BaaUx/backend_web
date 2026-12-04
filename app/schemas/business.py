from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class BusinessOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str
    category: str
    description: str | None = None
    address: str | None = None
    colony: str
    city: str
    state: str
    phone: str | None = None
    whatsapp: str | None = None
    logo_url: str | None = None
    plan: str
    is_active: bool
    is_admin: bool = False
    is_demo: bool = False
    demo_expires_at: datetime | None = None
    loyalty_enabled: bool = True
    points_per_currency: int = 0
    points_per_purchase: int = 0
    created_at: datetime


class BusinessUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=2, max_length=150)
    category: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=1500)
    address: str | None = Field(default=None, max_length=250)
    colony: str | None = Field(default=None, min_length=2, max_length=100)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, max_length=10)
    whatsapp: str | None = Field(default=None, max_length=15)
    logo_url: str | None = Field(default=None, max_length=500)


class PublicBusinessOut(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str
    slug: str
    description: str | None = None
    address: str | None = None
    colony: str
    city: str
    state: str
    phone: str | None = None
    whatsapp: str | None = None
    logo_url: str | None = None


class AccountUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    full_name: str | None = Field(default=None, min_length=2, max_length=180)
    current_password: str | None = Field(default=None, min_length=8, max_length=72)
    new_password: str | None = Field(default=None, min_length=8, max_length=72)
