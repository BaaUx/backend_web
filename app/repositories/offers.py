from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.db.base import utcnow
from app.models import Business, Offer, OfferView, Reservation

ACTIVE_RESERVATION_STATUSES = ("pending", "confirmed")


def _reserved_subquery():
    return (
        select(
            Reservation.offer_id,
            func.coalesce(func.sum(Reservation.quantity), 0).label("reserved"),
        )
        .where(Reservation.status.in_(ACTIVE_RESERVATION_STATUSES))
        .group_by(Reservation.offer_id)
        .subquery()
    )


def get_owned(db: Session, offer_id: int, business_id: int) -> Offer | None:
    return db.scalar(select(Offer).where(Offer.id == offer_id, Offer.business_id == business_id))


def get_by_public_id(db: Session, public_id: str) -> Offer | None:
    return db.scalar(
        select(Offer).options(joinedload(Offer.business)).where(Offer.public_id == public_id)
    )


def public_id_exists(db: Session, public_id: str) -> bool:
    return db.scalar(select(Offer.id).where(Offer.public_id == public_id)) is not None


def paginate(
    db: Session,
    business_id: int,
    *,
    status: str | None = None,
    q: str | None = None,
    page: int = 1,
    page_size: int = 10,
) -> tuple[list[tuple[Offer, int]], int]:
    reserved = _reserved_subquery()
    available = Offer.stock - func.coalesce(reserved.c.reserved, 0)
    now = utcnow()

    stmt = (
        select(Offer, func.coalesce(reserved.c.reserved, 0))
        .outerjoin(reserved, reserved.c.offer_id == Offer.id)
        .where(Offer.business_id == business_id)
    )

    if q:
        term = f"%{q.strip()}%"
        stmt = stmt.where(or_(Offer.title.ilike(term), Offer.description.ilike(term)))

    if status == "active":
        stmt = stmt.where(Offer.status == "active", Offer.expires_at > now, available > 0)
    elif status == "sold_out":
        stmt = stmt.where(Offer.status == "active", Offer.expires_at > now, available <= 0)
    elif status == "expired":
        stmt = stmt.where(Offer.expires_at <= now)
    elif status in {"paused", "closed"}:
        stmt = stmt.where(Offer.status == status)
    elif status == "draft":
        stmt = stmt.where(Offer.status == "draft")

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(
        stmt.order_by(Offer.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return [(row[0], int(row[1])) for row in rows], total


def public_paginate(
    db: Session,
    *,
    q: str | None = None,
    colony: str | None = None,
    category: str | None = None,
    business_slug: str | None = None,
    demo: bool = False,
    page: int = 1,
    page_size: int = 12,
) -> tuple[list[tuple[Offer, int]], int]:
    reserved = _reserved_subquery()
    available = Offer.stock - func.coalesce(reserved.c.reserved, 0)
    now = utcnow()

    stmt = (
        select(Offer, func.coalesce(reserved.c.reserved, 0))
        .join(Business, Business.id == Offer.business_id)
        .options(joinedload(Offer.business))
        .outerjoin(reserved, reserved.c.offer_id == Offer.id)
        .where(
            Offer.status == "active",
            Offer.expires_at > now,
            available > 0,
            Business.is_active.is_(True),
        )
    )
    if not demo:
        # Producción: nunca exponer comercios/ofertas de demostración.
        stmt = stmt.where(Business.is_demo.is_(False))
    if q:
        term = f"%{q.strip()}%"
        stmt = stmt.where(or_(Offer.title.ilike(term), Offer.description.ilike(term), Business.name.ilike(term)))
    if colony:
        stmt = stmt.where(Business.colony == colony)
    if category:
        stmt = stmt.where(Offer.category == category)
    if business_slug:
        stmt = stmt.where(Business.slug == business_slug)

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    # En demo se combinan catálogo real y demo, con los comercios reales primero.
    order_by = [Business.is_demo.asc(), Offer.expires_at.asc()] if demo else [Offer.expires_at.asc()]
    rows = db.execute(
        stmt.order_by(*order_by).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return [(row[0], int(row[1])) for row in rows], total


def colonies_with_offers(db: Session, *, demo: bool = False) -> list[str]:
    now = utcnow()
    stmt = (
        select(Business.colony)
        .join(Offer, Offer.business_id == Business.id)
        .where(
            Offer.status == "active",
            Offer.expires_at > now,
            Business.is_active.is_(True),
        )
    )
    if not demo:
        # Producción: nunca exponer colonias de comercios demo.
        stmt = stmt.where(Business.is_demo.is_(False))
    rows = db.execute(stmt.distinct().order_by(Business.colony)).all()
    return [row[0] for row in rows]


def active_titles(db: Session, business_id: int) -> list[tuple[int, str]]:
    return db.execute(
        select(Offer.id, Offer.title).where(
            Offer.business_id == business_id, Offer.status == "active", Offer.expires_at > utcnow()
        )
    ).all()  # type: ignore[return-value]


def reserved_map(db: Session, offer_ids: list[int]) -> dict[int, int]:
    if not offer_ids:
        return {}
    rows = db.execute(
        select(Reservation.offer_id, func.sum(Reservation.quantity))
        .where(
            Reservation.offer_id.in_(offer_ids),
            Reservation.status.in_(ACTIVE_RESERVATION_STATUSES),
        )
        .group_by(Reservation.offer_id)
    ).all()
    return {row[0]: int(row[1] or 0) for row in rows}


def reserved_units(db: Session, offer_id: int) -> int:
    return int(
        db.scalar(
            select(func.coalesce(func.sum(Reservation.quantity), 0)).where(
                Reservation.offer_id == offer_id,
                Reservation.status.in_(ACTIVE_RESERVATION_STATUSES),
            )
        )
        or 0
    )


def views_map(db: Session, offer_ids: list[int]) -> dict[int, int]:
    if not offer_ids:
        return {}
    rows = db.execute(
        select(OfferView.offer_id, func.count(OfferView.id))
        .where(OfferView.offer_id.in_(offer_ids))
        .group_by(OfferView.offer_id)
    ).all()
    return {row[0]: int(row[1]) for row in rows}


def reservations_map(db: Session, offer_ids: list[int]) -> dict[int, int]:
    if not offer_ids:
        return {}
    rows = db.execute(
        select(Reservation.offer_id, func.count(Reservation.id))
        .where(Reservation.offer_id.in_(offer_ids))
        .group_by(Reservation.offer_id)
    ).all()
    return {row[0]: int(row[1]) for row in rows}


def business_offers(db: Session, business_id: int) -> list[Offer]:
    return list(
        db.scalars(
            select(Offer).where(Offer.business_id == business_id).order_by(Offer.created_at.desc())
        ).all()
    )


def count_by_status(db: Session, business_id: int) -> dict[str, int]:
    rows = db.execute(
        select(Offer.status, func.count(Offer.id))
        .where(Offer.business_id == business_id)
        .group_by(Offer.status)
    ).all()
    return {row[0]: int(row[1]) for row in rows}


def record_view(db: Session, offer_id: int, source: str = "link") -> None:
    db.add(OfferView(offer_id=offer_id, source=source))
    db.flush()


def views_since(db: Session, business_id: int, since: datetime) -> list[OfferView]:
    return list(
        db.scalars(
            select(OfferView)
            .join(Offer, Offer.id == OfferView.offer_id)
            .where(Offer.business_id == business_id, OfferView.created_at >= since)
        ).all()
    )
