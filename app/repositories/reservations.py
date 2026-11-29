from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.db.base import utcnow
from app.models import Offer, Reservation


def get_owned(db: Session, reservation_id: int, business_id: int) -> Reservation | None:
    return db.scalar(
        select(Reservation)
        .join(Offer, Offer.id == Reservation.offer_id)
        .options(joinedload(Reservation.offer))
        .where(Reservation.id == reservation_id, Offer.business_id == business_id)
    )


def get_by_code(db: Session, code: str) -> Reservation | None:
    return db.scalar(
        select(Reservation)
        .options(joinedload(Reservation.offer).joinedload(Offer.business))
        .where(Reservation.public_code == code.upper())
    )


def paginate(
    db: Session,
    business_id: int,
    *,
    status: str | None = None,
    q: str | None = None,
    offer_id: int | None = None,
    page: int = 1,
    page_size: int = 10,
) -> tuple[list[Reservation], int]:
    stmt = (
        select(Reservation)
        .join(Offer, Offer.id == Reservation.offer_id)
        .options(joinedload(Reservation.offer))
        .where(Offer.business_id == business_id)
    )
    if status:
        stmt = stmt.where(Reservation.status == status)
    if offer_id:
        stmt = stmt.where(Reservation.offer_id == offer_id)
    if q:
        term = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Reservation.customer_name.ilike(term),
                Reservation.customer_phone.ilike(term),
                Reservation.public_code.ilike(term),
            )
        )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(
        db.scalars(
            stmt.order_by(Reservation.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return rows, total


def count_by_status(db: Session, business_id: int) -> dict[str, int]:
    rows = db.execute(
        select(Reservation.status, func.count(Reservation.id))
        .join(Offer, Offer.id == Reservation.offer_id)
        .where(Offer.business_id == business_id)
        .group_by(Reservation.status)
    ).all()
    return {row[0]: int(row[1]) for row in rows}


def active_quantity(db: Session, offer_id: int) -> int:
    return int(
        db.scalar(
            select(func.coalesce(func.sum(Reservation.quantity), 0)).where(
                Reservation.offer_id == offer_id,
                Reservation.status.in_(("pending", "confirmed")),
            )
        )
        or 0
    )


def recent(db: Session, business_id: int, limit: int = 5) -> list[Reservation]:
    return list(
        db.scalars(
            select(Reservation)
            .join(Offer, Offer.id == Reservation.offer_id)
            .options(joinedload(Reservation.offer))
            .where(Offer.business_id == business_id)
            .order_by(Reservation.created_at.desc())
            .limit(limit)
        ).all()
    )


def since(db: Session, business_id: int, start: datetime) -> list[Reservation]:
    return list(
        db.scalars(
            select(Reservation)
            .join(Offer, Offer.id == Reservation.offer_id)
            .options(joinedload(Reservation.offer))
            .where(Offer.business_id == business_id, Reservation.created_at >= start)
        ).all()
    )


def all_for_business(db: Session, business_id: int) -> list[Reservation]:
    return list(
        db.scalars(
            select(Reservation)
            .join(Offer, Offer.id == Reservation.offer_id)
            .options(joinedload(Reservation.offer))
            .where(Offer.business_id == business_id)
        ).all()
    )


def paginate_by_customer(
    db: Session, customer_id: int, *, page: int = 1, page_size: int = 20
) -> tuple[list[Reservation], int]:
    stmt = (
        select(Reservation)
        .options(joinedload(Reservation.offer).joinedload(Offer.business))
        .where(Reservation.customer_id == customer_id)
    )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(
        db.scalars(
            stmt.order_by(Reservation.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return rows, total


def duplicate_pending(db: Session, offer_id: int, phone: str) -> bool:
    return (
        db.scalar(
            select(Reservation.id).where(
                Reservation.offer_id == offer_id,
                Reservation.customer_phone == phone,
                Reservation.status.in_(("pending", "confirmed")),
            )
        )
        is not None
    )


def customer_quantity_for_offer(
    db: Session, offer_id: int, *, customer_id: int | None = None, phone: str | None = None
) -> int:
    conditions = [Reservation.offer_id == offer_id, Reservation.status.in_(("pending", "confirmed"))]
    if customer_id is not None:
        conditions.append(Reservation.customer_id == customer_id)
    elif phone:
        conditions.append(Reservation.customer_phone == phone)
    else:
        return 0
    return int(
        db.scalar(select(func.coalesce(func.sum(Reservation.quantity), 0)).where(*conditions)) or 0
    )


def expire_stale_pending(db: Session, business_id: int | None = None, grace_hours: int = 2) -> int:
    """Release units held by pending requests whose pickup window has passed."""
    from datetime import timedelta

    cutoff = utcnow() - timedelta(hours=grace_hours)
    stmt = select(Reservation).where(
        Reservation.status == "pending", Reservation.pickup_at < cutoff
    )
    if business_id is not None:
        stmt = stmt.join(Offer, Offer.id == Reservation.offer_id).where(
            Offer.business_id == business_id
        )
    expired = 0
    for reservation in db.scalars(stmt).all():
        reservation.status = "expired"
        expired += 1
    return expired
