from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError
from app.db.base import utcnow
from app.models import Business, Offer
from app.repositories import offers as offer_repo
from app.schemas.business import PublicBusinessOut
from app.schemas.common import Page
from app.schemas.offer import OfferCreate, OfferOut, OfferPublic, OfferUpdate
from app.utils.text import short_code

ACTIVE_RESERVATION_STATUSES = ("pending", "confirmed")
try:
    LOCAL_TZ = ZoneInfo("America/Merida")
except ZoneInfoNotFoundError:
    LOCAL_TZ = timezone(timedelta(hours=-6))


OFFER_MAX_DAYS_AHEAD = 7


def _assert_valid_expiry(expires: datetime, now: datetime | None = None) -> None:
    now = now or utcnow()
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires <= now:
        raise ConflictError("La vigencia debe ser futura.", "invalid_expiry")
    days_ahead = (expires.astimezone(LOCAL_TZ).date() - now.astimezone(LOCAL_TZ).date()).days
    if days_ahead < 0 or days_ahead > OFFER_MAX_DAYS_AHEAD:
        raise ConflictError(
            "Las ofertas pueden vencer hoy o dentro de los próximos 7 días.",
            "invalid_expiry",
        )


def effective_status(offer: Offer, reserved: int, now: datetime | None = None) -> str:
    now = now or utcnow()
    if offer.status != "active":
        return offer.status
    if offer.expires_at <= now:
        return "expired"
    if offer.stock - reserved <= 0:
        return "sold_out"
    return "active"


def _to_out(offer: Offer, reserved: int, views: int, reservations: int) -> OfferOut:
    return OfferOut(
        id=offer.id,
        public_id=offer.public_id,
        title=offer.title,
        description=offer.description,
        category=offer.category,
        image_url=offer.image_url,
        price_cents=offer.price_cents,
        original_price_cents=offer.original_price_cents,
        stock=offer.stock,
        branch_id=offer.branch_id,
        max_per_customer=offer.max_per_customer,
        payment_mode=offer.payment_mode,
        points_enabled=getattr(offer, "points_enabled", True),
        points_award=getattr(offer, "points_award", 0),
        redeem_enabled=getattr(offer, "redeem_enabled", False),
        redeem_points_cost=getattr(offer, "redeem_points_cost", 0),
        redeem_benefit=getattr(offer, "redeem_benefit", None),
        pickup_note=offer.pickup_note,
        status=offer.status,
        effective_status=effective_status(offer, reserved),
        expires_at=offer.expires_at,
        created_at=offer.created_at,
        available_units=max(offer.stock - reserved, 0),
        reserved_units=reserved,
        views_count=views,
        reservations_count=reservations,
    )


def serialize_offers(db: Session, rows: list[tuple[Offer, int]]) -> list[OfferOut]:
    ids = [offer.id for offer, _ in rows]
    view_counts = offer_repo.views_map(db, ids)
    reservation_counts = offer_repo.reservations_map(db, ids)
    return [
        _to_out(offer, reserved, view_counts.get(offer.id, 0), reservation_counts.get(offer.id, 0))
        for offer, reserved in rows
    ]


def to_out(db: Session, offer: Offer, reserved: int | None = None) -> OfferOut:
    reserved = offer_repo.reserved_units(db, offer.id) if reserved is None else reserved
    views = offer_repo.views_map(db, [offer.id]).get(offer.id, 0)
    reservations = offer_repo.reservations_map(db, [offer.id]).get(offer.id, 0)
    return _to_out(offer, reserved, views, reservations)


def list_offers(
    db: Session,
    business_id: int,
    *,
    status: str | None = None,
    q: str | None = None,
    page: int = 1,
    page_size: int = 10,
) -> Page[OfferOut]:
    rows, total = offer_repo.paginate(
        db, business_id, status=status, q=q, page=page, page_size=page_size
    )
    items = serialize_offers(db, rows)
    pages = (total + page_size - 1) // page_size
    return Page(items=items, total=total, page=page, page_size=page_size, pages=pages)


def get_owned(db: Session, business_id: int, offer_id: int) -> Offer:
    offer = offer_repo.get_owned(db, offer_id, business_id)
    if not offer:
        raise NotFoundError("La oferta no existe.")
    return offer


def _default_branch_id(db: Session, business_id: int) -> int | None:
    from app.models import Branch
    branch = db.scalar(select(Branch.id).where(Branch.business_id == business_id, Branch.is_active.is_(True)))
    return branch


def _validate_branch(db: Session, business_id: int, branch_id: int | None) -> None:
    if branch_id is None:
        return
    from app.models import Branch
    branch = db.get(Branch, branch_id)
    if not branch or branch.business_id != business_id:
        raise ConflictError("La sucursal no pertenece a este comercio.", "invalid_branch")


def create_offer(db: Session, business: Business, payload: OfferCreate) -> OfferOut:
    public_id = short_code(8)
    while offer_repo.public_id_exists(db, public_id):
        public_id = short_code(8)

    _validate_branch(db, business.id, payload.branch_id)
    _assert_valid_expiry(payload.expires_at)
    offer = Offer(
        business_id=business.id,
        public_id=public_id,
        title=payload.title.strip(),
        description=payload.description,
        category=payload.category,
        image_url=payload.image_url,
        price_cents=payload.price_cents,
        original_price_cents=payload.original_price_cents,
        stock=payload.stock,
        branch_id=payload.branch_id or _default_branch_id(db, business.id),
        max_per_customer=payload.max_per_customer,
        payment_mode=payload.payment_mode,
        points_enabled=payload.points_enabled,
        points_award=payload.points_award,
        redeem_enabled=payload.redeem_enabled,
        redeem_points_cost=payload.redeem_points_cost,
        redeem_benefit=payload.redeem_benefit,
        pickup_note=payload.pickup_note,
        expires_at=payload.expires_at,
    )
    db.add(offer)
    db.commit()
    db.refresh(offer)
    return to_out(db, offer, reserved=0)


def update_offer(db: Session, business: Business, offer_id: int, payload: OfferUpdate) -> OfferOut:
    offer = get_owned(db, business.id, offer_id)
    data = payload.model_dump(exclude_unset=True)
    _validate_branch(db, business.id, data.get("branch_id"))

    reserved = offer_repo.reserved_units(db, offer.id)
    if data.get("stock") is not None and data["stock"] < reserved:
        raise ConflictError(
            f"Hay {reserved} unidades apartadas. El stock no puede ser menor.", "stock_below_reserved"
        )

    price = data.get("price_cents", offer.price_cents)
    original = data.get("original_price_cents", offer.original_price_cents)
    if original < price:
        raise ConflictError(
            "El precio original no puede ser menor al precio de oferta.", "invalid_prices"
        )

    if data.get("expires_at") is not None:
        expires = data["expires_at"]
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        now = utcnow()
        if expires <= now:
            raise ConflictError("La nueva vigencia debe ser futura.", "invalid_expiry")
        _assert_valid_expiry(expires, now)

    for field, value in data.items():
        setattr(offer, field, value)

    db.commit()
    db.refresh(offer)
    return to_out(db, offer, reserved=reserved)


ALLOWED_OFFER_TRANSITIONS: dict[str, set[str]] = {
    "active": {"paused", "closed"},
    "paused": {"active", "closed"},
    "closed": set(),
}


def set_status(db: Session, business: Business, offer_id: int, status: str) -> OfferOut:
    offer = get_owned(db, business.id, offer_id)
    allowed = ALLOWED_OFFER_TRANSITIONS.get(offer.status, set())
    if status not in allowed:
        raise ConflictError(
            f"No puedes cambiar una oferta '{offer.status}' a '{status}'.",
            "invalid_offer_transition",
        )
    offer.status = status
    db.commit()
    db.refresh(offer)
    return to_out(db, offer)


def public_page(
    db: Session,
    *,
    q: str | None = None,
    colony: str | None = None,
    category: str | None = None,
    business_slug: str | None = None,
    demo: bool = False,
    page: int = 1,
    page_size: int = 12,
) -> Page[OfferPublic]:
    rows, total = offer_repo.public_paginate(
        db,
        q=q,
        colony=colony,
        category=category,
        business_slug=business_slug,
        demo=demo,
        page=page,
        page_size=page_size,
    )
    items = [_to_public(offer, reserved) for offer, reserved in rows]
    pages = (total + page_size - 1) // page_size
    return Page(items=items, total=total, page=page, page_size=page_size, pages=pages)


def public_detail(
    db: Session, public_id: str, *, track: bool = True, demo: bool = False
) -> OfferPublic:
    offer = offer_repo.get_by_public_id(db, public_id)
    if (
        not offer
        or offer.status != "active"
        or not offer.business.is_active
        or (not demo and offer.business.is_demo)
    ):
        # `demo=False` solo expone ofertas reales; `demo=True` acepta ambas.
        raise NotFoundError("Esta oferta ya no está disponible.")

    reserved = offer_repo.reserved_units(db, offer.id)
    status_value = effective_status(offer, reserved)
    if track and status_value == "active":
        offer_repo.record_view(db, offer.id, source="link")
        db.commit()

    return _to_public(offer, reserved)


def _to_public(offer: Offer, reserved: int) -> OfferPublic:
    business = offer.business
    return OfferPublic(
        public_id=offer.public_id,
        title=offer.title,
        description=offer.description,
        category=offer.category,
        image_url=offer.image_url,
        price_cents=offer.price_cents,
        original_price_cents=offer.original_price_cents,
        available_units=max(offer.stock - reserved, 0),
        max_per_customer=offer.max_per_customer,
        points_enabled=getattr(offer, "points_enabled", True),
        points_award=getattr(offer, "points_award", 0),
        redeem_enabled=getattr(offer, "redeem_enabled", False),
        redeem_points_cost=getattr(offer, "redeem_points_cost", 0),
        redeem_benefit=getattr(offer, "redeem_benefit", None),
        pickup_note=offer.pickup_note,
        status=effective_status(offer, reserved),
        expires_at=offer.expires_at,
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
