import logging
import re
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.errors import AppError, ConflictError, NotFoundError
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
from app.services import loyalty, notifications, push
from app.utils.text import reservation_code

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"confirmed", "rejected", "cancelled", "picked_up", "expired"},
    "confirmed": {"picked_up", "cancelled", "expired"},
}
RESERVATION_HOLD_HOURS = 1
PICKUP_OPEN_MARGIN_MINUTES = 15
PICKUP_TOLERANCE_MINUTES = 15
MAX_UNITS_PER_RESERVATION = 3
MAX_ACTIVE_RESERVATIONS = 2
NO_SHOW_WINDOW_DAYS = 7
NO_SHOW_BLOCK_HOURS = 24
NO_SHOW_THRESHOLD = 2
MAX_CANCELS_PER_DAY = 3
CUSTOMER_CANCEL_REASON = "Cancelada por el cliente."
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


def _parse_hour(value: str | None) -> time | None:
    if not value:
        return None
    try:
        hours, minutes = value.split(":")
        return time(int(hours), int(minutes))
    except (TypeError, ValueError):
        return None


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _local_combine(day, hour: time) -> datetime:
    return datetime.combine(day, hour, tzinfo=LOCAL_TZ)


def _pickup_window(now: datetime, business: Business | None, offer: Offer) -> tuple[datetime, datetime]:
    """Return (pickup_at, expires_at) in UTC, honoring the merchant schedule.

    Open now (at least 15 minutes before closing): pickup immediately and hold
    for up to one hour or until closing. Closed (or closing in under 15
    minutes): schedule the pickup at the next opening and hold for up to one
    hour of that day. Without a schedule the original one-hour hold applies.
    """
    offer_expires = _aware(offer.expires_at)
    if not business or not business.opens_at or not business.closes_at:
        expires_at = now + timedelta(hours=RESERVATION_HOLD_HOURS)
        if offer_expires is not None:
            expires_at = min(expires_at, offer_expires)
        return now, expires_at

    opens = _parse_hour(business.opens_at)
    closes = _parse_hour(business.closes_at)
    if not opens or not closes:
        expires_at = now + timedelta(hours=RESERVATION_HOLD_HOURS)
        if offer_expires is not None:
            expires_at = min(expires_at, offer_expires)
        return now, expires_at

    local_now = now.astimezone(LOCAL_TZ)
    closing_today = _local_combine(local_now.date(), closes)
    minutes_to_close = (closing_today - local_now).total_seconds() / 60
    is_open_now = opens <= local_now.time() < closes

    if is_open_now and minutes_to_close >= PICKUP_OPEN_MARGIN_MINUTES:
        pickup_local = local_now
        expires_local = min(
            local_now + timedelta(hours=RESERVATION_HOLD_HOURS), closing_today
        )
    else:
        if local_now.time() < opens:
            next_open_local = _local_combine(local_now.date(), opens)
        else:
            next_open_local = _local_combine(local_now.date() + timedelta(days=1), opens)

        if offer_expires is not None and offer_expires < next_open_local + timedelta(
            minutes=PICKUP_OPEN_MARGIN_MINUTES
        ):
            raise AppError(
                "Esta promoción vence antes de que el comercio vuelva a abrir.",
                status_code=400,
                code="offer_expires_before_open",
            )
        pickup_local = next_open_local
        next_close_local = _local_combine(next_open_local.date(), closes)
        expires_local = min(
            next_open_local + timedelta(hours=RESERVATION_HOLD_HOURS), next_close_local
        )

    pickup_at = pickup_local.astimezone(timezone.utc)
    expires_at = expires_local.astimezone(timezone.utc)
    if offer_expires is not None:
        expires_at = min(expires_at, offer_expires)
    return pickup_at, expires_at


def _no_show_block_message(no_shows: int, unblock_at: datetime) -> str:
    local = unblock_at.astimezone(LOCAL_TZ)
    return (
        f"Tienes {no_shows} apartados vencidos en los últimos {NO_SHOW_WINDOW_DAYS} días. "
        f"Podrás volver a apartar a partir del {local:%d/%m/%Y %H:%M}."
    )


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

    if payload.quantity > MAX_UNITS_PER_RESERVATION:
        raise ConflictError(
            f"Puedes apartar máximo {MAX_UNITS_PER_RESERVATION} unidades por reserva.",
            "quantity_limit",
        )

    available = offer.stock - reserved
    if payload.quantity > available:
        if available <= 0:
            raise ConflictError("Esta oferta ya fue apartada por otros clientes.", "insufficient_stock")
        raise ConflictError(f"Solo quedan {available} unidades disponibles.", "insufficient_stock")

    if customer_id is not None:
        active_count = reservation_repo.count_active_confirmed(db, customer_id)
        if active_count >= MAX_ACTIVE_RESERVATIONS:
            raise ConflictError(
                f"Ya tienes {MAX_ACTIVE_RESERVATIONS} apartados activos. "
                "Recoge o cancela uno antes de apartar otro.",
                "active_reservation_limit",
            )

        no_shows, last_no_show = reservation_repo.recent_no_shows(
            db, customer_id, now - timedelta(days=NO_SHOW_WINDOW_DAYS)
        )
        last_no_show = _aware(last_no_show)
        if (
            no_shows >= NO_SHOW_THRESHOLD
            and last_no_show is not None
            and now - last_no_show < timedelta(hours=NO_SHOW_BLOCK_HOURS)
        ):
            unblock_at = last_no_show + timedelta(hours=NO_SHOW_BLOCK_HOURS)
            raise AppError(
                _no_show_block_message(no_shows, unblock_at),
                status_code=403,
                code="no_show_block",
            )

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

    # Pickup window: now when open, or the next opening when closed.
    business = db.get(Business, offer.business_id)
    pickup, expires_at = _pickup_window(now, business, offer)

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
    try:
        push.send_to_business(
            db,
            offer.business_id,
            title="¡Nuevo apartado!",
            body=f"Código {reservation.public_code} · Guárdalo aparte",
            data={"reservation_code": reservation.public_code},
        )
    except Exception:
        logger.exception("No se pudo enviar el push del nuevo apartado.")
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
            # The unit was already discounted on pickup, so put it back in stock.
            reservation.offer.stock += reservation.quantity
            loyalty.reverse_for_cancellation(
                db, reservation.customer_id, business,
                reservation.offer.price_cents * reservation.quantity, reservation.public_code, offer=reservation.offer,
            )
        # Cancelled reservations are never counted as no-shows: the no-show
        # rule only looks at status == "expired" (see create_public).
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
    if new_status == "cancelled":
        try:
            push.send_to_customer(
                db,
                reservation.customer_id,
                title="Apartado cancelado",
                body=(
                    f"Tu apartado {reservation.public_code} se canceló porque se agotó en tienda"
                ),
                data={"reservation_code": reservation.public_code},
            )
        except Exception:
            logger.exception("No se pudo enviar el push de la cancelación.")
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
    cancels = reservation_repo.customer_cancel_count_recent(
        db, customer_id, recent_cutoff, reason=CUSTOMER_CANCEL_REASON
    )
    if cancels >= MAX_CANCELS_PER_DAY:
        raise ConflictError("Has alcanzado el límite de cancelaciones por hoy. Intenta más tarde.", "cancel_limit")

    if reservation.points_redeemed and reservation.customer_id:
        business = db.get(Business, reservation.offer.business_id)
        if business:
            loyalty.refund_redeem_for_reservation(db, reservation.customer_id, business, reservation.points_redeemed, reservation.public_code)
    reservation.status = "cancelled"
    reservation.cancelled_at = utcnow()
    reservation.cancellation_reason = CUSTOMER_CANCEL_REASON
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
    reservation = reservation_repo.get_by_code(db, code)
    if not reservation or reservation.offer.business_id != business.id:
        raise NotFoundError("No encontramos este apartado en tu comercio.")
    if reservation.status == "picked_up":
        raise ConflictError("Este apartado ya fue recogido.", "already_picked_up")
    if reservation.status in ("cancelled", "rejected"):
        raise ConflictError("Este apartado fue cancelado y no se puede validar.", "invalid_pickup")
    if reservation.status not in ("pending", "confirmed", "expired"):
        raise ConflictError("Este apartado no se puede validar.", "invalid_pickup")

    now = utcnow()
    expires_at = _aware(reservation.expires_at)
    tolerance_deadline = (
        expires_at + timedelta(minutes=PICKUP_TOLERANCE_MINUTES) if expires_at else None
    )
    if tolerance_deadline is not None and now > tolerance_deadline:
        # Too late even for the 15-minute tolerance: expire it and reject.
        _sweep(db, business.id)
        db.commit()
        raise ConflictError("Este apartado ya venció.", "reservation_expired")

    if reservation.status == "expired":
        # The unit was released when the hold expired; only reassign it when
        # there is still enough free stock for this reservation.
        reserved = offer_repo.reserved_units(db, reservation.offer_id)
        if reservation.offer.stock - reserved < reservation.quantity:
            raise ConflictError(
                "Este apartado ya venció y la unidad fue reasignada.",
                "reservation_expired",
            )

    # lock reservation row for idempotent pickup
    locked = db.scalar(select(Reservation).where(Reservation.id == reservation.id).with_for_update())
    if not locked:
        raise NotFoundError("No encontramos este apartado.")
    if locked.status == "picked_up":
        raise ConflictError("Este apartado ya fue recogido.", "already_picked_up")
    if locked.status in ("cancelled", "rejected"):
        raise ConflictError("Este apartado fue cancelado y no se puede validar.", "invalid_pickup")
    if locked.status not in ("pending", "confirmed", "expired"):
        raise ConflictError("Este apartado no se puede validar.", "invalid_pickup")

    locked_expires = _aware(locked.expires_at)
    if locked_expires is not None and now > locked_expires + timedelta(
        minutes=PICKUP_TOLERANCE_MINUTES
    ):
        raise ConflictError("Este apartado ya venció.", "reservation_expired")
    if locked.status == "expired":
        reserved = offer_repo.reserved_units(db, locked.offer_id)
        if locked.offer.stock - reserved < locked.quantity:
            raise ConflictError(
                "Este apartado ya venció y la unidad fue reasignada.",
                "reservation_expired",
            )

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
            opens_at=business.opens_at,
            closes_at=business.closes_at,
        ),
    )


def set_stale_expired(db: Session, business_id: int | None = None) -> None:
    _sweep(db, business_id)
    db.commit()
