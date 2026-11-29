from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_business
from app.db.session import get_db
from app.models import Business
from app.schemas.common import Page
from app.schemas.offer import OfferCreate, OfferOut, OfferStatusUpdate, OfferUpdate
from app.services import offers as offer_service

router = APIRouter(prefix="/offers", tags=["Ofertas"])


@router.get("", response_model=Page[OfferOut])
def list_offers(
    status_filter: str | None = Query(default=None, alias="status"),
    q: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    business: Business = Depends(get_current_business),
    db: Session = Depends(get_db),
):
    return offer_service.list_offers(
        db, business.id, status=status_filter, q=q, page=page, page_size=page_size
    )


@router.post("", response_model=OfferOut, status_code=status.HTTP_201_CREATED)
def create_offer(
    payload: OfferCreate,
    business: Business = Depends(get_current_business),
    db: Session = Depends(get_db),
):
    return offer_service.create_offer(db, business, payload)


@router.get("/{offer_id}", response_model=OfferOut)
def get_offer(
    offer_id: int,
    business: Business = Depends(get_current_business),
    db: Session = Depends(get_db),
):
    offer = offer_service.get_owned(db, business.id, offer_id)
    return offer_service.to_out(db, offer)


@router.patch("/{offer_id}", response_model=OfferOut)
def update_offer(
    offer_id: int,
    payload: OfferUpdate,
    business: Business = Depends(get_current_business),
    db: Session = Depends(get_db),
):
    return offer_service.update_offer(db, business, offer_id, payload)


@router.patch("/{offer_id}/status", response_model=OfferOut)
def update_offer_status(
    offer_id: int,
    payload: OfferStatusUpdate,
    business: Business = Depends(get_current_business),
    db: Session = Depends(get_db),
):
    return offer_service.set_status(db, business, offer_id, payload.status)
