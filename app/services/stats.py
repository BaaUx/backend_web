from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.models import Offer, Reservation
from app.repositories import offers as offer_repo
from app.repositories import reservations as reservation_repo
from app.schemas.dashboard import (
    AnalyticsOut,
    AnalyticsTotals,
    DailyPoint,
    DashboardOut,
    TopOffer,
)
from app.services.offers import effective_status
from app.services.reservations import to_out


def _rate(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 3) if denominator else 0.0


def _day_key(value: datetime) -> str:
    return value.astimezone(timezone.utc).date().isoformat()


def _empty_series(start: date, days: int) -> dict[str, dict]:
    series: dict[str, dict] = {}
    for offset in range(days):
        key = (start + timedelta(days=offset)).isoformat()
        series[key] = {"views": 0, "reservations": 0, "pickups": 0, "revenue_cents": 0}
    return series


def _top_offers(
    offers: list[Offer],
    reserved: dict[int, int],
    views_by_offer: Counter,
    reservations_by_offer: Counter,
    pickups_by_offer: Counter,
    revenue_by_offer: Counter,
    limit: int = 5,
) -> list[TopOffer]:
    ranked = sorted(
        offers,
        key=lambda offer: (
            revenue_by_offer.get(offer.id, 0),
            pickups_by_offer.get(offer.id, 0),
            views_by_offer.get(offer.id, 0),
        ),
        reverse=True,
    )
    result: list[TopOffer] = []
    for offer in ranked[:limit]:
        result.append(
            TopOffer(
                id=offer.id,
                public_id=offer.public_id,
                title=offer.title,
                image_url=offer.image_url,
                views=views_by_offer.get(offer.id, 0),
                reservations=reservations_by_offer.get(offer.id, 0),
                picked_up=pickups_by_offer.get(offer.id, 0),
                revenue_cents=revenue_by_offer.get(offer.id, 0),
                available_units=max(offer.stock - reserved.get(offer.id, 0), 0),
                stock=offer.stock,
                price_cents=offer.price_cents,
                effective_status=effective_status(offer, reserved.get(offer.id, 0)),
            )
        )
    return result


def dashboard(db: Session, business_id: int) -> DashboardOut:
    offers = offer_repo.business_offers(db, business_id)
    reservations = reservation_repo.all_for_business(db, business_id)
    reserved = offer_repo.reserved_map(db, [offer.id for offer in offers])

    all_views = offer_repo.views_map(db, [offer.id for offer in offers])
    all_reservation_counts = offer_repo.reservations_map(db, [offer.id for offer in offers])

    status_counts = Counter(reservation.status for reservation in reservations)
    picked = [reservation for reservation in reservations if reservation.status == "picked_up"]

    pickups_by_offer = Counter()
    revenue_by_offer = Counter()
    units_sold = 0
    revenue_cents = 0
    savings_cents = 0
    for reservation in picked:
        offer = reservation.offer
        quantity = reservation.quantity
        units_sold += quantity
        revenue = max(offer.price_cents * quantity - (reservation.redeem_discount_cents or 0), 0)
        revenue_cents += revenue
        savings_cents += max(offer.original_price_cents - offer.price_cents, 0) * quantity
        pickups_by_offer[offer.id] += quantity
        revenue_by_offer[offer.id] += revenue

    views_total = sum(all_views.values())
    reservations_total = len(reservations)

    pending = status_counts.get("pending", 0)
    confirmed = status_counts.get("confirmed", 0)
    picked_up_count = status_counts.get("picked_up", 0)
    active_offers = sum(
        1
        for offer in offers
        if effective_status(offer, reserved.get(offer.id, 0)) == "active"
    )

    today = utcnow().date()
    start_day = today - timedelta(days=6)
    start_dt = datetime.combine(start_day, time.min, tzinfo=timezone.utc)
    series = _empty_series(start_day, 7)
    for view in offer_repo.views_since(db, business_id, start_dt):
        key = _day_key(view.created_at)
        if key in series:
            series[key]["views"] += 1
    for reservation in reservations:
        if reservation.created_at >= start_dt:
            key = _day_key(reservation.created_at)
            if key in series:
                series[key]["reservations"] += 1
        if reservation.picked_up_at and reservation.picked_up_at >= start_dt:
            key = _day_key(reservation.picked_up_at)
            if key in series:
                series[key]["pickups"] += 1
                series[key]["revenue_cents"] += max(
                    reservation.offer.price_cents * reservation.quantity
                    - (reservation.redeem_discount_cents or 0),
                    0,
                )

    top = _top_offers(
        offers,
        reserved,
        Counter(all_views),
        Counter(all_reservation_counts),
        pickups_by_offer,
        revenue_by_offer,
    )

    return DashboardOut(
        offers_active=active_offers,
        offers_total=len(offers),
        reservations_pending=pending,
        reservations_confirmed=confirmed,
        views_total=views_total,
        reservations_total=reservations_total,
        picked_up_total=picked_up_count,
        units_sold=units_sold,
        revenue_cents=revenue_cents,
        savings_cents=savings_cents,
        reservation_rate=_rate(reservations_total, views_total),
        pickup_rate=_rate(picked_up_count, picked_up_count + confirmed),
        recent_reservations=[to_out(reservation) for reservation in reservation_repo.recent(db, business_id, 6)],
        top_offers=top,
        weekly=[DailyPoint(date=key, **values) for key, values in series.items()],
    )


def analytics(db: Session, business_id: int, days: int = 30) -> AnalyticsOut:
    days = max(1, min(days, 365))
    today = utcnow().date()
    start_day = today - timedelta(days=days - 1)
    start_dt = datetime.combine(start_day, time.min, tzinfo=timezone.utc)

    offers = offer_repo.business_offers(db, business_id)
    all_reservations = reservation_repo.all_for_business(db, business_id)
    reserved = offer_repo.reserved_map(db, [offer.id for offer in offers])

    views = offer_repo.views_since(db, business_id, start_dt)
    new_reservations = [r for r in all_reservations if r.created_at >= start_dt]
    pickups = [r for r in all_reservations if r.picked_up_at and r.picked_up_at >= start_dt]

    series = _empty_series(start_day, days)
    views_by_offer = Counter()
    for view in views:
        key = _day_key(view.created_at)
        if key in series:
            series[key]["views"] += 1
        views_by_offer[view.offer_id] += 1

    reservations_by_offer = Counter()
    for reservation in new_reservations:
        key = _day_key(reservation.created_at)
        if key in series:
            series[key]["reservations"] += 1
        reservations_by_offer[reservation.offer_id] += 1

    pickups_by_offer = Counter()
    revenue_by_offer = Counter()
    revenue_cents = 0
    savings_cents = 0
    for reservation in pickups:
        key = _day_key(reservation.picked_up_at)  # type: ignore[arg-type]
        revenue = max(
            reservation.offer.price_cents * reservation.quantity
            - (reservation.redeem_discount_cents or 0),
            0,
        )
        if key in series:
            series[key]["pickups"] += 1
            series[key]["revenue_cents"] += revenue
        revenue_cents += revenue
        savings_cents += max(
            reservation.offer.original_price_cents - reservation.offer.price_cents, 0
        ) * reservation.quantity
        pickups_by_offer[reservation.offer_id] += 1
        revenue_by_offer[reservation.offer_id] += revenue

    confirmed_count = sum(1 for r in all_reservations if r.status == "confirmed")
    picked_count = sum(1 for r in all_reservations if r.status == "picked_up")

    top = _top_offers(
        offers,
        reserved,
        views_by_offer,
        reservations_by_offer,
        pickups_by_offer,
        revenue_by_offer,
    )

    return AnalyticsOut(
        days=days,
        totals=AnalyticsTotals(
            views=len(views),
            reservations=len(new_reservations),
            pickups=len(pickups),
            revenue_cents=revenue_cents,
            savings_cents=savings_cents,
            reservation_rate=_rate(len(new_reservations), len(views)),
            pickup_rate=_rate(picked_count, picked_count + confirmed_count),
        ),
        by_status=dict(Counter(r.status for r in all_reservations)),
        series=[DailyPoint(date=key, **values) for key, values in series.items()],
        top_offers=top,
    )
