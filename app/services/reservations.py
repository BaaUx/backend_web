import re
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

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
from app.services import loyalty
from app.utils.text import reservation_code

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"confirmed", "rejected", "cancelled", "picked_up"},
    "confirmed": {"picked_up", "cancelled"},
}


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
        offer=_offer_summary(reservation.offer),
    )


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
    reservation_repo.expire_stale_pending(db, business_id)
    db.commit()
    rows, total = reservation_repo.paginate(
        db, business_id, status=status, q=q, offer_id=offer_id, page=page, page_size=page_size
    )
    pages = (total + page_size - 1) // page_size
    return Page(
        items=[to_out(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
        pages=pages,
    )


def get_reservation(db: Session, business_id: int, reservation_id: int) -> ReservationOut:
    reservation = reservation_repo.get_owned(db, reservation_id, business_id)
    if not reservation:
        raise NotFoundError("La reserva no existe.")
    return to_out(reservation)


def create_public(
    db: Session, offer: Offer, payload: ReservationCreate, customer_id: int | None = None
) -> ReservationOut:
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
        raise ConflictError(
            f"Solo quedan {available} unidades disponibles.", "insufficient_stock"
        )

    # Per-customer limit (by customer account or phone)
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

    pickup = payload.pickup_at
    if pickup.tzinfo is None:
        pickup = pickup.replace(tzinfo=timezone.utc)
    if pickup <= now:
        raise ConflictError("La hora de recogida debe ser futura.", "invalid_pickup")
    if pickup > offer.expires_at:
        raise ConflictError("La hora de recogida debe estar dentro de la vigencia.", "pickup_after_expiry")
    if pickup > now + timedelta(days=7):
        raise ConflictError("Elige una hora de recogida dentro de los próximos 7 días.", "pickup_too_far")

    phone = normalize_phone(payload.customer_phone)
    if reservation_repo.duplicate_pending(db, offer.id, phone):
        raise ConflictError(
            "Ya tienes una solicitud activa para esta oferta. Revisa tu código de reserva.",
            "duplicate_reservation",
        )

    code = reservation_code()
    while reservation_repo.get_by_code(db, code):
        code = reservation_code()

    expires_at = pickup + timedelta(hours=2)
    payment_mode = getattr(offer, "payment_mode", "in_store") or "in_store"
    payment_status = "pending"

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
        status="pending",
        payment_status=payment_status,
    )
    db.add(reservation)
    db.commit()
    db.refresh(reservation)
    reservation.offer = offer
    return to_out(reservation)


def update_status(db: Session, business: Business, reservation_id: int, new_status: str) -> ReservationOut:
    reservation = reservation_repo.get_owned(db, reservation_id, business.id)
    if not reservation:
        raise NotFoundError("La reserva no existe.")

    allowed = ALLOWED_TRANSITIONS.get(reservation.status, set())
    if new_status not in allowed:
        raise ConflictError(
            f"No puedes cambiar una reserva de '{reservation.status}' a '{new_status}'.",
            "invalid_transition",
        )

    now = utcnow()
    was_picked = reservation.status == "picked_up"
    if new_status == "picked_up":
        if reservation.offer.stock < reservation.quantity:
            raise ConflictError("El stock de la oferta no permite cerrar esta recogida.", "insufficient_stock")
        reservation.offer.stock -= reservation.quantity
        reservation.picked_up_at = now
        reservation.redeemed_at = now
        reservation.payment_status = "paid"
        loyalty.award_for_pickup(
            db, reservation.customer_id, business,
            reservation.offer.price_cents * reservation.quantity, reservation.public_code,
        )
    elif new_status == "confirmed":
        reservation.confirmed_at = now
    elif new_status == "cancelled":
        reservation.cancelled_at = now
        reservation.cancellation_reason = reservation.cancellation_reason or "Cancelada por el comercio."
        if was_picked:
            loyalty.reverse_for_cancellation(
                db, reservation.customer_id, business,
                reservation.offer.price_cents * reservation.quantity, reservation.public_code,
            )

    reservation.status = new_status
    db.commit()
    db.refresh(reservation)
    return to_out(reservation)


def correct_delivery(db: Session, admin: Business, reservation_id: int) -> ReservationOut:
    """Admin-only correction of a delivery confirmed by mistake.

    Restores stock, returns the reservation to confirmed, reverses the points
    awarded for the pickup and writes an audit record. All changes commit together.
    """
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
        f"correccion:{reservation.public_code}",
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
    # Code lookup first
    if query.upper().startswith("BAA-") or len(query) <= 12:
        reservation = reservation_repo.get_by_code(db, query)
        if reservation and reservation.offer.business_id == business.id:
            reservation_repo.expire_stale_pending(db, business.id)
            db.commit()
            return [to_out(reservation)]
    rows, _ = reservation_repo.paginate(db, business.id, q=query, page=1, page_size=20)
    reservation_repo.expire_stale_pending(db, business.id)
    db.commit()
    return [to_out(r) for r in rows]
    reservation = reservation_repo.get_owned(db, reservation_id, business.id)
    if not reservation:
        raise NotFoundError("La reserva no existe.")

    allowed = ALLOWED_TRANSITIONS.get(reservation.status, set())
    if new_status not in allowed:
        raise ConflictError(
            f"No puedes cambiar una reserva de '{reservation.status}' a '{new_status}'.",
            "invalid_transition",
        )

    now = utcnow()
    if new_status == "picked_up":
        if reservation.offer.stock < reservation.quantity:
            raise ConflictError("El stock de la oferta no permite cerrar esta recogida.", "insufficient_stock")
        reservation.offer.stock -= reservation.quantity
        reservation.picked_up_at = now
        reservation.redeemed_at = now
        reservation.payment_status = "paid"
    elif new_status == "confirmed":
        reservation.confirmed_at = now
    elif new_status == "cancelled":
        reservation.cancelled_at = now

    reservation.status = new_status
    db.commit()
    db.refresh(reservation)
    return to_out(reservation)


def public_lookup(db: Session, code: str) -> PublicReservationOut:
    reservation = reservation_repo.get_by_code(db, code)
    if not reservation:
        raise NotFoundError("No encontramos una reserva con ese código.")
    business = reservation.offer.business
    return PublicReservationOut(
        public_code=reservation.public_code,
        branch_id=reservation.branch_id,
        customer_name=reservation.customer_name,
        quantity=reservation.quantity,
        pickup_at=reservation.pickup_at,
        notes=reservation.notes,
        status=reservation.status,
        created_at=reservation.created_at,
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
    reservation_repo.expire_stale_pending(db, business_id)
    db.commit()
