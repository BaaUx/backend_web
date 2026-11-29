from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy.orm import Session

from app.api.deps import get_current_business, get_current_customer, get_db
from app.models import Business, Customer
from app.repositories import loyalty as loyalty_repo
from app.services import loyalty as loyalty_service

router = APIRouter(tags=["Fidelización"])


class RewardIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    points_cost: int = Field(ge=1, le=100000)
    stock: int = Field(ge=0, le=100000)


@router.get("/customer/points")
def my_points(customer: Customer = Depends(get_current_customer), db: Session = Depends(get_db)):
    return loyalty_service.balances(db, customer.id)


@router.get("/customer/points/{business_id}/movements")
def my_movements(business_id: int, customer: Customer = Depends(get_current_customer), db: Session = Depends(get_db)):
    return loyalty_service.movements(db, customer.id, business_id)


@router.get("/customer/rewards")
def available_rewards(customer: Customer = Depends(get_current_customer), db: Session = Depends(get_db)):
    return loyalty_repo.active_rewards(db)


@router.post("/customer/rewards/{reward_id}/redeem", status_code=status.HTTP_201_CREATED)
def redeem(reward_id: int, customer: Customer = Depends(get_current_customer), db: Session = Depends(get_db)):
    r = loyalty_service.redeem_reward(db, reward_id, customer.id)
    return {"code": r.code, "status": r.status}


@router.get("/business/rewards")
def business_rewards(business: Business = Depends(get_current_business), db: Session = Depends(get_db)):
    return loyalty_repo.rewards_for_business(db, business.id)


@router.post("/business/rewards", status_code=status.HTTP_201_CREATED)
def create_reward(payload: RewardIn, business: Business = Depends(get_current_business), db: Session = Depends(get_db)):
    return loyalty_service.create_reward(db, business.id, payload.name, payload.points_cost, payload.stock, payload.description)


@router.get("/business/movements")
def business_movements(business: Business = Depends(get_current_business), db: Session = Depends(get_db)):
    return loyalty_repo.movements_for_business(db, business.id)


@router.patch("/business/loyalty")
def configure_loyalty(payload: dict, business: Business = Depends(get_current_business), db: Session = Depends(get_db)):
    business.loyalty_enabled = bool(payload.get("loyalty_enabled", business.loyalty_enabled))
    business.points_per_currency = int(payload.get("points_per_currency", business.points_per_currency))
    business.points_per_purchase = int(payload.get("points_per_purchase", business.points_per_purchase))
    db.commit()
    return {"loyalty_enabled": business.loyalty_enabled, "points_per_currency": business.points_per_currency, "points_per_purchase": business.points_per_purchase}
