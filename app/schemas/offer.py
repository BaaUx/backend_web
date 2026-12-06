from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

try:
    LOCAL_TZ = ZoneInfo("America/Merida")
except ZoneInfoNotFoundError:
    LOCAL_TZ = timezone(timedelta(hours=-6))

from app.schemas.business import PublicBusinessOut


class OfferBase(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=3, max_length=100)
    description: str | None = Field(default=None, max_length=1500)
    category: str = Field(default="Frutas", max_length=80)
    image_url: str | None = Field(default=None, max_length=2048)
    price_cents: int = Field(ge=1, le=10_000_000)
    original_price_cents: int = Field(ge=1, le=10_000_000)
    stock: int = Field(ge=1, le=100_000)
    branch_id: int | None = Field(default=None)
    max_per_customer: int = Field(default=0, ge=0, le=100)
    payment_mode: str = Field(default="in_store", pattern="^(in_store|prepaid)$")
    points_enabled: bool = True
    points_award: int = Field(default=0, ge=0, le=100000)
    redeem_enabled: bool = False
    redeem_points_cost: int = Field(default=0, ge=0, le=100000)
    redeem_benefit: str | None = Field(default=None, max_length=255)
    pickup_note: str | None = Field(default=None, max_length=1000)
    expires_at: datetime

    @model_validator(mode="after")
    def check_prices(self):
        if self.original_price_cents < self.price_cents:
            raise ValueError("El precio original no puede ser menor al precio de oferta.")
        return self


class OfferCreate(OfferBase):
    title: str = Field(min_length=3, max_length=140)

    @field_validator("expires_at")
    @classmethod
    def expires_in_future(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        if value <= now:
            raise ValueError("La vigencia debe ser posterior a este momento.")
        local_expiry = value.astimezone(LOCAL_TZ)
        local_now = now.astimezone(LOCAL_TZ)
        days_ahead = (local_expiry.date() - local_now.date()).days
        if days_ahead < 0 or days_ahead > 7:
            raise ValueError("La vigencia debe ser hoy o dentro de los próximos 7 días.")
        return value


class OfferUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=3, max_length=140)
    description: str | None = Field(default=None, max_length=1500)
    category: str | None = Field(default=None, max_length=80)
    image_url: str | None = Field(default=None, max_length=2048)
    price_cents: int | None = Field(default=None, ge=1, le=10_000_000)
    original_price_cents: int | None = Field(default=None, ge=1, le=10_000_000)
    stock: int | None = Field(default=None, ge=1, le=100_000)
    branch_id: int | None = Field(default=None)
    max_per_customer: int | None = Field(default=None, ge=0, le=100)
    payment_mode: str | None = Field(default=None, pattern="^(in_store|prepaid)$")
    points_enabled: bool | None = None
    points_award: int | None = Field(default=None, ge=0, le=100000)
    redeem_enabled: bool | None = None
    redeem_points_cost: int | None = Field(default=None, ge=0, le=100000)
    redeem_benefit: str | None = Field(default=None, max_length=255)
    pickup_note: str | None = Field(default=None, max_length=1000)
    expires_at: datetime | None = None
    status: str | None = Field(default=None, pattern="^(active|paused|closed)$")


class OfferOut(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: int
    public_id: str
    title: str
    description: str | None
    category: str
    image_url: str | None
    price_cents: int
    original_price_cents: int
    stock: int
    branch_id: int | None = None
    max_per_customer: int = 0
    payment_mode: str = "in_store"
    points_enabled: bool = True
    points_award: int = 0
    redeem_enabled: bool = False
    redeem_points_cost: int = 0
    redeem_benefit: str | None = None
    pickup_note: str | None
    status: str
    effective_status: str
    expires_at: datetime
    created_at: datetime
    available_units: int
    reserved_units: int
    views_count: int
    reservations_count: int


class OfferPublic(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    public_id: str
    title: str
    description: str | None
    category: str
    image_url: str | None
    price_cents: int
    original_price_cents: int
    available_units: int
    max_per_customer: int = 0
    points_enabled: bool = True
    points_award: int = 0
    redeem_enabled: bool = False
    redeem_points_cost: int = 0
    redeem_benefit: str | None = None
    pickup_note: str | None
    status: str
    expires_at: datetime
    business: PublicBusinessOut


class OfferStatusUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    status: str = Field(pattern="^(active|paused|closed)$")


class OfferAiDraftResponse(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=140)
    description: str | None = Field(default=None, max_length=1500)
    original_price_cents: int | None = Field(default=None, ge=1)
    price_cents: int | None = Field(default=None, ge=1)
    stock: int | None = Field(default=None, ge=1)
    expires_time_local: str | None = None

    @field_validator("expires_time_local")
    @classmethod
    def valid_local_time(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        import re

        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
            return None
        return value
