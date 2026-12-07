from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_customer, get_db
from app.core.errors import NotFoundError
from app.db.session import get_db
from app.models import Offer
from app.repositories import businesses as business_repo
from app.repositories import offers as offer_repo
from app.schemas.common import Page
from app.schemas.offer import OfferPublic
from app.schemas.public import PublicBusinessPage
from app.schemas.reservation import PublicReservationOut, ReservationCreate, ReservationOut
from app.services import offers as offer_service
from app.services import reservations as reservation_service

router = APIRouter(prefix="/public", tags=["Catálogo público"])


@router.get("/commercial")
def commercial_config(db: Session = Depends(get_db)):
    from app.models import CommercialConfig
    cfg = db.get(CommercialConfig, 1)
    if not cfg:
        raise NotFoundError("Configuración comercial no disponible.")
    return {
        "monthly_price_cents": cfg.monthly_price_cents,
        "annual_price_cents": cfg.annual_price_cents,
        "extra_branch_monthly_cents": cfg.extra_branch_monthly_cents,
        "extra_branch_annual_cents": cfg.extra_branch_annual_cents,
        "trial_days": cfg.trial_days,
        "demo_enabled": cfg.demo_enabled,
        "is_available": cfg.is_available,
        "title": cfg.title,
        "description": cfg.description,
        "terms": cfg.terms,
    }


from pydantic import BaseModel, EmailStr, Field, ConfigDict

from app.models import ContractRequest


class ContractRequestIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    business_name: str = Field(min_length=2, max_length=150)
    contact_name: str = Field(min_length=2, max_length=180)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=10)
    period: str = Field(default="monthly", pattern="^(monthly|annual)$")
    extra_branches: int = Field(default=0, ge=0, le=50)
    notes: str | None = Field(default=None, max_length=1000)


@router.post("/contract-requests", status_code=status.HTTP_201_CREATED)
def request_contract(payload: ContractRequestIn, db: Session = Depends(get_db)):
    request = ContractRequest(**payload.model_dump())
    db.add(request)
    db.commit()
    db.refresh(request)
    return {"id": request.id, "status": request.status}


@router.get("/offers", response_model=Page[OfferPublic])
def explore_offers(
    q: str | None = None,
    colony: str | None = None,
    category: str | None = None,
    demo: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=12, ge=1, le=48),
    db: Session = Depends(get_db),
):
    return offer_service.public_page(
        db, q=q, colony=colony, category=category, demo=demo, page=page, page_size=page_size
    )


@router.get("/offers/colonies", response_model=list[str])
def list_colonies(demo: bool = Query(default=False), db: Session = Depends(get_db)):
    return offer_repo.colonies_with_offers(db, demo=demo)


@router.get("/offers/{public_id}", response_model=OfferPublic)
def offer_detail(
    public_id: str,
    track: bool = True,
    demo: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    return offer_service.public_detail(db, public_id, track=track, demo=demo)


@router.post(
    "/offers/{public_id}/reservations",
    response_model=ReservationOut,
    status_code=status.HTTP_201_CREATED,
)
def create_reservation(
    public_id: str,
    payload: ReservationCreate,
    customer=Depends(get_current_customer),
    db: Session = Depends(get_db),
):
    offer = offer_repo.get_by_public_id(db, public_id)
    if not offer:
        raise NotFoundError("Esta oferta ya no está disponible.")
    return reservation_service.create_public(db, offer, payload, customer_id=customer.id)


@router.get("/reservations/{code}", response_model=PublicReservationOut)
def reservation_lookup(code: str, db: Session = Depends(get_db)):
    return reservation_service.public_lookup(db, code)


@router.get("/businesses/{slug}", response_model=PublicBusinessPage)
def business_page(
    slug: str,
    demo: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=24, ge=1, le=48),
    db: Session = Depends(get_db),
):
    business = business_repo.get_by_slug(db, slug)
    if not business or not business.is_active or (not demo and business.is_demo):
        # `demo=False` solo expone comercios reales; `demo=True` acepta ambas.
        raise NotFoundError("No encontramos este comercio.")
    offers = offer_service.public_page(
        db, business_slug=slug, demo=demo, page=page, page_size=page_size
    )
    from app.schemas.business import PublicBusinessOut

    return PublicBusinessPage(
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
        offers=offers,
    )
