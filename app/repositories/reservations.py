from datetime import datetime

import logging

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.db.base import utcnow
from app.models import Offer, Reservation

logger = logging.getLogger("baaux.reservations")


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


def get_for_customer(db: Session, reservation_id: int, customer_id: int) -> Reservation | None:
    return db.scalar(
        select(Reservation)
        .options(joinedload(Reservation.offer).joinedload(Offer.business))
        .where(Reservation.id == reservation_id, Reservation.customer_id == customer_id)
    )


def get_for_customer_by_code(db: Session, code: str, customer_id: int) -> Reservation | None:
    return db.scalar(
        select(Reservation)
        .options(joinedload(Reservation.offer).joinedload(Offer.business))
        .where(Reservation.public_code == code.upper(), Reservation.customer_id == customer_id)
    )


def count_active_confirmed(db: Session, customer_id: int) -> int:
    """Apartados ``confirmed`` que aún no vencen (o sin fecha límite).

    El límite de 2 apartados simultáneos no debe consumirse por reservas
    vencidas que todavía no han pasado por el barrido de expiración.
    """
    now = utcnow()
    return int(
        db.scalar(
            select(func.count(Reservation.id)).where(
                Reservation.customer_id == customer_id,
                Reservation.status == "confirmed",
                or_(Reservation.expires_at.is_(None), Reservation.expires_at > now),
            )
        )
        or 0
    )


def recent_no_shows(
    db: Session, customer_id: int, since: datetime
) -> tuple[int, datetime | None]:
    conditions = (
        Reservation.customer_id == customer_id,
        Reservation.status == "expired",
        Reservation.expires_at.is_not(None),
        Reservation.expires_at >= since,
    )
    count = int(db.scalar(select(func.count(Reservation.id)).where(*conditions)) or 0)
    last = db.scalar(
        select(Reservation.expires_at)
        .where(*conditions)
        .order_by(Reservation.expires_at.desc())
        .limit(1)
    )
    return count, last


def customer_cancel_count_recent(
    db: Session, customer_id: int, since: datetime, reason: str | None = None
) -> int:
    conditions = [
        Reservation.customer_id == customer_id,
        Reservation.status == "cancelled",
        Reservation.cancelled_at.is_not(None),
        Reservation.cancelled_at >= since,
    ]
    if reason:
        # Only cancellations initiated by the customer count towards the quota.
        conditions.append(Reservation.cancellation_reason == reason)
    return int(db.scalar(select(func.count(Reservation.id)).where(*conditions)) or 0)


def expire_stale_pending(db: Session, business_id: int | None = None, grace_hours: int = 2) -> int:
    """Legacy name kept for compatibility; expires pending/confirmed reservations past deadline."""
    return expire_overdue(db, business_id=business_id)


def expire_overdue(db: Session, business_id: int | None = None) -> int:
    """Expire pending/confirmed reservations whose pickup deadline (expires_at) passed.
    Refunds redeemed points idempotently.
    """
    from app.models import Business, PointsMovement, LoyaltyAccount

    now = utcnow()
    stmt = (
        select(Reservation)
        .options(joinedload(Reservation.offer).joinedload(Offer.business))
        .where(
            Reservation.status.in_(("pending", "confirmed")),
            Reservation.expires_at.is_not(None),
            Reservation.expires_at < now,
        )
    )
    if business_id is not None:
        stmt = stmt.join(Offer, Offer.id == Reservation.offer_id).where(Offer.business_id == business_id)
    expired = 0
    for reservation in db.scalars(stmt).all():
        if reservation.status not in ("pending", "confirmed"):
            continue
        # refund redeemed points idempotently
        pts = int(getattr(reservation, "points_redeemed", 0) or 0)
        cid = reservation.customer_id
        if pts > 0 and cid:
            business = reservation.offer.business
            if business and business.loyalty_enabled:
                existing_refund = db.scalar(
                    select(PointsMovement.id).join(LoyaltyAccount, LoyaltyAccount.id == PointsMovement.account_id)
                    .where(
                        LoyaltyAccount.customer_id == cid,
                        LoyaltyAccount.business_id == business.id,
                        PointsMovement.reason == "devolucion_canje",
                        PointsMovement.reference == reservation.public_code,
                    )
                )
                reserved_mv = db.scalar(
                    select(PointsMovement.id).join(LoyaltyAccount, LoyaltyAccount.id == PointsMovement.account_id)
                    .where(
                        LoyaltyAccount.customer_id == cid,
                        LoyaltyAccount.business_id == business.id,
                        PointsMovement.reason == "canje_reserva",
                        PointsMovement.reference == reservation.public_code,
                    )
                )
                if reserved_mv and not existing_refund:
                    account = db.scalar(
                        select(LoyaltyAccount).where(
                            LoyaltyAccount.customer_id == cid, LoyaltyAccount.business_id == business.id
                        )
                    )
                    if account:
                        account.points += pts
                        db.add(PointsMovement(account_id=account.id, delta=pts, reason="devolucion_canje", reference=reservation.public_code))
        reservation.status = "expired"
        reservation.updated_at = now
        expired += 1
        try:
            from app.services import notifications as _notif
            _notif.notify_reservation_expired(db, reservation)
        except Exception:
            logger.exception("No se pudo notificar la reserva vencida %s", reservation.public_code)
    if expired:
        db.flush()
    return expired
