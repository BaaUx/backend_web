from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_business
from app.db.session import get_db
from app.models import Business, Subscription
from app.schemas.business import BusinessOut, BusinessUpdate
from app.services import auth as auth_service

router = APIRouter(prefix="/business", tags=["Comercio"])


@router.get("", response_model=BusinessOut)
def get_business(business: Business = Depends(get_current_business)):
    return business


@router.get("/subscription")
def my_subscription(business: Business = Depends(get_current_business), db: Session = Depends(get_db)):
    sub = db.scalar(select(Subscription).where(Subscription.business_id == business.id))
    if not sub:
        return {"status": "none", "is_demo": business.is_demo, "demo_expires_at": business.demo_expires_at}
    return {
        "status": sub.status,
        "period": sub.period,
        "price_cents": sub.price_cents,
        "extra_branches_authorized": sub.extra_branches_authorized,
        "expires_at": sub.expires_at,
        "next_renewal_at": sub.next_renewal_at,
        "is_demo": business.is_demo,
        "demo_expires_at": business.demo_expires_at,
    }


@router.patch("", response_model=BusinessOut)
def update_business(
    payload: BusinessUpdate,
    business: Business = Depends(get_current_business),
    db: Session = Depends(get_db),
):
    return auth_service.update_business(db, business, payload)
