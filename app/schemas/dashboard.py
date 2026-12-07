from pydantic import BaseModel, ConfigDict

from app.schemas.reservation import ReservationOut


class DashboardStats(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    offers_active: int
    offers_total: int
    reservations_pending: int
    reservations_confirmed: int
    views_total: int
    reservations_total: int
    picked_up_total: int
    units_sold: int
    revenue_cents: int
    savings_cents: int
    reservation_rate: float
    pickup_rate: float


class DailyPoint(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    date: str
    views: int
    reservations: int
    pickups: int
    revenue_cents: int


class TopOffer(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: int
    public_id: str
    title: str
    image_url: str | None
    views: int
    reservations: int
    picked_up: int
    revenue_cents: int
    available_units: int
    stock: int
    price_cents: int
    effective_status: str


class DashboardOut(DashboardStats):
    recent_reservations: list[ReservationOut]
    top_offers: list[TopOffer]
    weekly: list[DailyPoint]


class AnalyticsTotals(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    views: int
    reservations: int
    pickups: int
    revenue_cents: int
    savings_cents: int
    reservation_rate: float
    pickup_rate: float


class AnalyticsOut(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    days: int
    totals: AnalyticsTotals
    by_status: dict[str, int]
    series: list[DailyPoint]
    top_offers: list[TopOffer]
