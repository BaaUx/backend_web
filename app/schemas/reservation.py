from datetime import datetime, timezone

from pydantic import BaseModel, Field, field_validator, ConfigDict

from app.schemas.business import PublicBusinessOut


class ReservationOfferOut(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: int
    public_id: str
    title: str
    image_url: str | None
    price_cents: int
    original_price_cents: int
    expires_at: datetime
    business_name: str | None = None
    business_slug: str | None = None


class ReservationCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    customer_name: str = Field(min_length=2, max_length=100)
    customer_phone: str = Field(min_length=10, max_length=30)
    quantity: int = Field(ge=1, le=20)
    pickup_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=1000)
    redeem_points: bool = False

    @field_validator("customer_phone")
    @classmethod
    def valid_phone(cls, value: str) -> str:
        digits = "".join(ch for ch in value if ch.isdigit())
        if len(digits) != 10:
            raise ValueError("Escribe un teléfono mexicano de 10 dígitos.")
        return value

    @field_validator("pickup_at")
    @classmethod
    def pickup_in_future(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return value
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        if value <= datetime.now(timezone.utc):
            raise ValueError("La hora de recogida debe ser futura.")
        return value


class ReservationOut(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: int
    public_code: str
    branch_id: int | None = None
    customer_name: str
    customer_phone: str
    quantity: int
    pickup_at: datetime
    expires_at: datetime | None = None
    notes: str | None
    status: str
    payment_status: str = "pending"
    created_at: datetime
    confirmed_at: datetime | None
    picked_up_at: datetime | None
    redeemed_at: datetime | None = None
    cancelled_at: datetime | None = None
    cancellation_reason: str | None = None
    customer_id: int | None = None
    subtotal_cents: int = 0
    points_redeemed: int = 0
    redeem_discount_cents: int = 0
    amount_due_cents: int = 0
    points_awarded: int = 0
    offer: ReservationOfferOut


class PublicReservationOut(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    public_code: str
    branch_id: int | None = None
    customer_name: str
    quantity: int
    pickup_at: datetime
    expires_at: datetime | None = None
    notes: str | None
    status: str
    created_at: datetime
    subtotal_cents: int = 0
    points_redeemed: int = 0
    redeem_discount_cents: int = 0
    amount_due_cents: int = 0
    points_awarded: int = 0
    offer: ReservationOfferOut
    business: PublicBusinessOut


class ReservationStatusUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    status: str = Field(pattern="^(confirmed|rejected|picked_up|cancelled)$")
