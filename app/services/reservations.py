import logging
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.errors import ConflictError, NotFoundError
from app.db.base import utcnow
from app.models import AuditLog, Business, Offer, Reservation
from app.repositories import offers as offer_repo
from app.repositories import reservations as reservation_repo
from app.schemas.business import PublicBusinessOut
from app.schemas.common import Page
from app.schemas.reservation import (
    PublicReservationOut,
    ReservationCreate,
    ReservationOfferOut,
    ReservationOut,
)
from app.services.offers import effective_status
from app.services import loyalty, notifications
from app.utils.text import reservation_code

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"confirmed", "rejected", "cancelled", "picked_up", "expired"},
    "confirmed": {"picked_up", "cancelled", "expired"},
}
RESERVATION_HOLD_HOURS = 1
MAX_CANCELS_PER_DAY = 3
logger = logging.getLogger("baaux.reservations")
try:
    LOCAL_TZ = ZoneInfo("America/Merida")
except ZoneInfoNotFoundError:
    LOCAL_TZ = timezone(timedelta(hours=-6))


def normalize_phone(value: str) -> str:
    digits = re.sub(r"\D", "", value)
    if len(digits) == 13 and digits.startswith("521"):
        digits = "52" + digits[3:]
    return digits


def _offer_summary(offer: Offer) -> ReservationOfferOut:
    return ReservationOfferOut(
        id=offer.id,
        public_id=offer.public_id,
        title=offer.title,
        image_url=offer.image_url,
        price_cents=offer.price_cents,
        original_price_cents=offer.original_price_cents,
        expires_at=offer.expires_at,
        business_name=getattr(offer.business, "name", None),
        business_slug=getattr(offer.business, "slug", None),
    )


def to_out(reservation: Reservation) -> ReservationOut:
    discount = getattr(reservation, "redeem_discount_cents", 0) or 0
    subtotal = reservation.offer.price_cents * reservation.quantity
    return ReservationOut(
        id=reservation.id,
        public_code=reservation.public_code,
        branch_id=reservation.branch_id,
        customer_name=reservation.customer_name,
        customer_phone=reservation.customer_phone,
        quantity=reservation.quantity,
        pickup_at=reservation.pickup_at,
        expires_at=reservation.expires_at,
        notes=reservation.notes,
        status=reservation.status,
        payment_status=reservation.payment_status,
        created_at=reservation.created_at,
        confirmed_at=reservation.confirmed_at,
        picked_up_at=reservation.picked_up_at,
        redeemed_at=reservation.redeemed_at,
        cancelled_at=reservation.cancelled_at,
        cancellation_reason=reservation.cancellation_reason,
        customer_id=reservation.customer_id,
        subtotal_cents=subtotal,
        points_redeemed=getattr(reservation, "points_redeemed", 0) or 0,
        redeem_discount_cents=discount,
        amount_due_cents=max(subtotal - discount, 0),
        points_awarded=getattr(reservation, "points_awarded", 0) or 0,
        offer=_offer_summary(reservation.offer),
    )


def _sweep(db: Session, business_id: int | None = None) -> None:
    # expire_overdue notifies each expired reservation internally.
    reservation_repo.expire_overdue(db, business_id=business_id)
    # near-expiry notifications (15 min window)
    now = utcnow()
    soon = now + timedelta(minutes=15)
    stmt = select(Reservation).options(joinedload(Reservation.offer).joinedload(Offer.business)).where(
        Reservation.status == "confirmed",
        Reservation.expires_at.is_not(None),
        Reservation.expires_at > now,
        Reservation.expires_at <= soon,
    )
    if business_id is not None:
        stmt = stmt.join(Offer, Offer.id == Reservation.offer_id).where(Offer.business_id == business_id)
    for r in db.scalars(stmt).all():
        notifications.notify_near_expiry(db, r)


def list_reservations(
    db: Session,
    business_id: int,
    *,
    status: str | None = None,
    q: str | None = None,
    offer_id: int | None = None,
    page: int = 1,
    page_size: int = 10,
) -> Page[ReservationOut]:
    _sweep(db, business_id)
    db.commit()
    rows, total = reservation_repo.paginate(
        db, business_id, status=status, q=q, offer_id=offer_id, page=page, page_size=page_size
    )
    pages = (total + page_size - 1) // page_size
    return Page(items=[to_out(row) for row in rows], total=total, page=page, page_size=page_size, pages=pages)


def get_reservation(db: Session, business_id: int, reservation_id: int) -> ReservationOut:
    _sweep(db, business_id)
    db.commit()
    reservation = reservation_repo.get_owned(db, reservation_id, business_id)
    if not reservation:
        raise NotFoundError("La reserva no existe.")
    return to_out(reservation)


def create_public(
    db: Session, offer: Offer, payload: ReservationCreate, customer_id: int | None = None
) -> ReservationOut:
    # Atomic: lock offer row to prevent oversell
    locked_offer = db.scalar(select(Offer).where(Offer.id == offer.id).with_for_update())
    if not locked_offer:
        raise NotFoundError("Esta oferta ya no está disponible.")
    offer = locked_offer

    _sweep(db, offer.business_id)
    now = utcnow()
    reserved = offer_repo.reserved_units(db, offer.id)
    status_value = effective_status(offer, reserved, now)
    if status_value == "expired":
        raise ConflictError("Esta oferta ya venció.", "offer_expired")
    if status_value == "sold_out":
        raise ConflictError("Ya no quedan unidades disponibles.", "offer_sold_out")
    if status_value != "active":
        raise ConflictError("Esta oferta no está disponible.", "offer_unavailable")

    available = offer.stock - reserved
    if payload.quantity > available:
        if available <= 0:
            raise ConflictError("Esta oferta ya fue apartada por otros clientes.", "insufficient_stock")
        raise ConflictError(f"Solo quedan {available} unidades disponibles.", "insufficient_stock")

    max_per = getattr(offer, "max_per_customer", 0) or 0
    if max_per > 0:
        existing_qty = reservation_repo.customer_quantity_for_offer(
            db, offer.id, customer_id=customer_id, phone=payload.customer_phone
        )
        if existing_qty + payload.quantity > max_per:
            raise ConflictError(
                f"El límite por cliente es de {max_per} unidades y ya apartaste {existing_qty}.",
                "per_customer_limit",
            )

    phone = normalize_phone(payload.customer_phone)
    if reservation_repo.duplicate_pending(db, offer.id, phone):
        raise ConflictError(
            "Ya tienes un apartado activo para esta oferta. Revisa Mis pedidos.",
            "duplicate_reservation",
        )
    if customer_id is not None:
        existing_customer = db.scalar(
            select(Reservation.id).where(
                Reservation.offer_id == offer.id,
                Reservation.customer_id == customer_id,
                Reservation.status.in_(("pending", "confirmed")),
            )
        )
        if existing_customer:
            raise ConflictError("Ya tienes un apartado activo para esta oferta.", "duplicate_reservation")

    # 1-hour pickup deadline from reservation creation
    expires_at = now + timedelta(hours=RESERVATION_HOLD_HOURS)
    pickup = expires_at  # deadline is the pickup limit

    points_redeemed = 0
    redeem_discount_cents = 0
    if getattr(payload, "redeem_points", False):
        if not customer_id:
            raise ConflictError("Debes iniciar sesión para canjear puntos.", "redeem_auth_required")
        if not getattr(offer, "redeem_enabled", False) or int(getattr(offer, "redeem_points_cost", 0) or 0) <= 0:
            raise ConflictError("Esta oferta no permite canje de puntos.", "redeem_not_available")
        business = db.get(Business, offer.business_id)
        if not business or not business.loyalty_enabled:
            raise ConflictError("El programa de puntos no está disponible.", "loyalty_disabled")
        points_redeemed = int(offer.redeem_points_cost)
        # Real monetary benefit: cover one unit's price, capped by the reservation subtotal.
        redeem_discount_cents = min(offer.price_cents, offer.price_cents * payload.quantity)

    code = reservation_code()
    while reservation_repo.get_by_code(db, code):
        code = reservation_code()

    payment_mode = getattr(offer, "payment_mode", "in_store") or "in_store"
    reservation = Reservation(
        offer_id=offer.id,
        branch_id=offer.branch_id,
        customer_id=customer_id,
        public_code=code,
        customer_name=payload.customer_name.strip(),
        customer_phone=phone,
        quantity=payload.quantity,
        pickup_at=pickup,
        expires_at=expires_at,
        notes=payload.notes,
        status="confirmed",
        payment_status="pending",
        confirmed_at=now,
        points_redeemed=points_redeemed,
        redeem_discount_cents=redeem_discount_cents,
    )
    db.add(reservation)
    db.flush()  # reserve units visible inside tx

    # recheck after flush for safety
    reserved_after = offer_repo.reserved_units(db, offer.id)
    if reserved_after > offer.stock:
        db.rollback()
        raise ConflictError("Ya no quedan unidades disponibles.", "insufficient_stock")

    if points_redeemed > 0 and customer_id:
        business = db.get(Business, offer.business_id)
        loyalty.reserve_redeem_for_reservation(db, customer_id, business, points_redeemed, code)

    db.commit()
    db.refresh(reservation)
    reservation.offer = offer
    try:
        notifications.notify_reservation_confirmed(db, reservation)
        db.commit()
    except Exception:
        logger.exception("No se pudieron registrar las notificaciones de la reserva.")
        db.rollback()
    return to_out(reservation)


def update_status(db: Session, business: Business, reservation_id: int, new_status: str) -> ReservationOut:
    _sweep(db, business.id)
    reservation = reservation_repo.get_owned(db, reservation_id, business.id)
    if not reservation:
        raise NotFoundError("La reserva no existe.")
    if reservation.status == new_status:
        return to_out(reservation)

    allowed = ALLOWED_TRANSITIONS.get(reservation.status, set())
    if new_status not in allowed:
        raise ConflictError(
            f"No puedes cambiar una reserva de '{reservation.status}' a '{new_status}'.",
            "invalid_transition",
        )

    now = utcnow()
    was_picked = reservation.status == "picked_up"
    if new_status == "picked_up":
        if reservation.expires_at and reservation.expires_at < now:
            reservation.status = "expired"
            db.commit()
            raise ConflictError("Este apartado ya venció.", "reservation_expired")
        if reservation.offer.stock < reservation.quantity:
            raise ConflictError("El stock de la oferta no permite cerrar esta recogida.", "insufficient_stock")
        reservation.offer.stock -= reservation.quantity
        reservation.picked_up_at = now
        reservation.redeemed_at = now
        reservation.payment_status = "paid"
        awarded = loyalty.award_for_pickup(
            db, reservation.customer_id, business,
            reservation.offer.price_cents * reservation.quantity, reservation.public_code, offer=reservation.offer,
        )
        if awarded:
            reservation.points_awarded = awarded
    elif new_status == "confirmed":
        reservation.confirmed_at = now
    elif new_status == "cancelled":
        reservation.cancelled_at = now
        reservation.cancellation_reason = reservation.cancellation_reason or "Cancelada por el comercio."
        if reservation.points_redeemed and reservation.customer_id:
            loyalty.refund_redeem_for_reservation(db, reservation.customer_id, business, reservation.points_redeemed, reservation.public_code)
        if was_picked:
            loyalty.reverse_for_cancellation(
                db, reservation.customer_id, business,
                reservation.offer.price_cents * reservation.quantity, reservation.public_code, offer=reservation.offer,
            )
    elif new_status == "expired":
        if reservation.points_redeemed and reservation.customer_id:
            loyalty.refund_redeem_for_reservation(db, reservation.customer_id, business, reservation.points_redeemed, reservation.public_code)

    reservation.status = new_status
    db.commit()
    db.refresh(reservation)
    try:
        if new_status == "picked_up":
            notifications.notify_reservation_picked_up(db, reservation, getattr(reservation, "points_awarded", 0) or 0)
        elif new_status == "cancelled":
            notifications.notify_reservation_cancelled(db, reservation, by="business")
        elif new_status == "expired":
            notifications.notify_reservation_expired(db, reservation)
        db.commit()
    except Exception:
        logger.exception("No se pudieron registrar las notificaciones de la reserva.")
        db.rollback()
    return to_out(reservation)


def cancel_by_customer(db: Session, customer_id: int, code: str) -> ReservationOut:
    reservation = reservation_repo.get_for_customer_by_code(db, code, customer_id)
    if not reservation:
        raise NotFoundError("No encontramos este apartado.")
    _sweep(db, reservation.offer.business_id)
    db.refresh(reservation)
    if reservation.status in ("picked_up",):
        raise ConflictError("No puedes cancelar un apartado que ya fue recogido.", "invalid_cancel")
    if reservation.status in ("expired", "cancelled", "rejected"):
        raise ConflictError("Este apartado ya no se puede cancelar.", "invalid_cancel")
    if reservation.status not in ("pending", "confirmed"):
        raise ConflictError("Este apartado no se puede cancelar.", "invalid_cancel")

    recent_cutoff = utcnow() - timedelta(hours=24)
    cancels = reservation_repo.customer_cancel_count_recent(db, customer_id, recent_cutoff)
    if cancels >= MAX_CANCELS_PER_DAY:
        raise ConflictError("Has alcanzado el límite de cancelaciones por hoy. Intenta más tarde.", "cancel_limit")

    if reservation.points_redeemed and reservation.customer_id:
        business = db.get(Business, reservation.offer.business_id)
        if business:
            loyalty.refund_redeem_for_reservation(db, reservation.customer_id, business, reservation.points_redeemed, reservation.public_code)
    reservation.status = "cancelled"
    reservation.cancelled_at = utcnow()
    reservation.cancellation_reason = "Cancelada por el cliente."
    db.commit()
    db.refresh(reservation)
    try:
        notifications.notify_reservation_cancelled(db, reservation, by="customer")
        db.commit()
    except Exception:
        logger.exception("No se pudieron registrar las notificaciones de la reserva.")
        db.rollback()
    return to_out(reservation)


def confirm_pickup(db: Session, business: Business, code: str) -> ReservationOut:
    _sweep(db, business.id)
    reservation = reservation_repo.get_by_code(db, code)
    if not reservation or reservation.offer.business_id != business.id:
        raise NotFoundError("No encontramos este apartado en tu comercio.")
    if reservation.status == "picked_up":
        raise ConflictError("Este apartado ya fue recogido.", "already_picked_up")
    if reservation.status in ("cancelled", "rejected"):
        raise ConflictError("Este apartado fue cancelado y no se puede validar.", "invalid_pickup")
    if reservation.status == "expired" or (reservation.expires_at and reservation.expires_at < utcnow()):
        reservation.status = "expired"
        db.commit()
        raise ConflictError("Este apartado ya venció.", "reservation_expired")
    if reservation.status not in ("pending", "confirmed"):
        raise ConflictError("Este apartado no se puede validar.", "invalid_pickup")

    # lock reservation row for idempotent pickup
    locked = db.scalar(select(Reservation).where(Reservation.id == reservation.id).with_for_update())
    if not locked:
        raise NotFoundError("No encontramos este apartado.")
    if locked.status == "picked_up":
        raise ConflictError("Este apartado ya fue recogido.", "already_picked_up")
    if locked.status not in ("pending", "confirmed"):
        raise ConflictError("Este apartado no se puede validar.", "invalid_pickup")

    now = utcnow()
    if locked.offer.stock < locked.quantity:
        raise ConflictError("El stock de la oferta no permite cerrar esta recogida.", "insufficient_stock")
    locked.offer.stock -= locked.quantity
    locked.status = "picked_up"
    locked.picked_up_at = now
    locked.redeemed_at = now
    locked.payment_status = "paid"
    awarded = loyalty.award_for_pickup(
        db, locked.customer_id, business,
        locked.offer.price_cents * locked.quantity, locked.public_code, offer=locked.offer,
    )
    if awarded:
        locked.points_awarded = awarded
    db.commit()
    db.refresh(locked)
    try:
        notifications.notify_reservation_picked_up(db, locked, awarded)
        db.commit()
    except Exception:
        logger.exception("No se pudieron registrar las notificaciones de la reserva.")
        db.rollback()
    return to_out(locked)


def correct_delivery(db: Session, admin: Business, reservation_id: int) -> ReservationOut:
    """Admin-only correction of a delivery confirmed by mistake."""
    reservation = db.get(Reservation, reservation_id)
    if not reservation:
        raise NotFoundError("La reserva no existe.")
    if reservation.status != "picked_up":
        raise ConflictError("Solo se pueden corregir entregas ya confirmadas.", "invalid_correction")
    offer = db.get(Offer, reservation.offer_id)
    owner = db.get(Business, offer.business_id)
    offer.stock += reservation.quantity
    reservation.status = "confirmed"
    reservation.picked_up_at = None
    reservation.redeemed_at = None
    reservation.payment_status = "pending"
    loyalty.reverse_for_cancellation(
        db, reservation.customer_id, owner,
        offer.price_cents * reservation.quantity,
        f"correccion:{reservation.public_code}", offer=offer,
    )
    db.add(AuditLog(
        actor_user_id=admin.owner_id,
        business_id=admin.id,
        reservation_id=reservation.id,
        action="corregir_entrega",
        details=(
            f"Corrección de entrega {reservation.public_code} del comercio {owner.name}. "
            f"Stock +{reservation.quantity}, puntos revertidos, estado confirmed."
        ),
    ))
    db.commit()
    db.refresh(reservation)
    return to_out(reservation)


def lookup_for_business(db: Session, business: Business, query: str) -> list[ReservationOut]:
    query = (query or "").strip()
    if not query:
        return []
    _sweep(db, business.id)
    db.commit()
    if query.upper().startswith("BAA-") or len(query) <= 12:
        reservation = reservation_repo.get_by_code(db, query)
        if reservation and reservation.offer.business_id == business.id:
            return [to_out(reservation)]
    rows, _ = reservation_repo.paginate(db, business.id, q=query, page=1, page_size=20)
    return [to_out(r) for r in rows]


def public_lookup(db: Session, code: str) -> PublicReservationOut:
    reservation = reservation_repo.get_by_code(db, code)
    if not reservation:
        raise NotFoundError("No encontramos una reserva con ese código.")
    # sweep only this business
    reservation_repo.expire_overdue(db, business_id=reservation.offer.business_id)
    db.commit()
    db.refresh(reservation)
    business = reservation.offer.business
    discount = getattr(reservation, "redeem_discount_cents", 0) or 0
    subtotal = reservation.offer.price_cents * reservation.quantity
    return PublicReservationOut(
        public_code=reservation.public_code,
        branch_id=reservation.branch_id,
        customer_name=reservation.customer_name,
        quantity=reservation.quantity,
        pickup_at=reservation.pickup_at,
        expires_at=reservation.expires_at,
        notes=reservation.notes,
        status=reservation.status,
        created_at=reservation.created_at,
        subtotal_cents=subtotal,
        points_redeemed=getattr(reservation, "points_redeemed", 0) or 0,
        redeem_discount_cents=discount,
        amount_due_cents=max(subtotal - discount, 0),
        points_awarded=getattr(reservation, "points_awarded", 0) or 0,
        offer=_offer_summary(reservation.offer),
        business=PublicBusinessOut(
            name=business.name,
            slug=business.slug,
            description=business.description,
            address=business.address,
            colony=business.colony,
            city=business.city,
            state=business.state,
            phone=business.phone,
            whatsapp=business.whatsapp,
            logo_url=business.logo_url,
        ),
    )


def set_stale_expired(db: Session, business_id: int | None = None) -> None:
    _sweep(db, business_id)
    db.commit()
