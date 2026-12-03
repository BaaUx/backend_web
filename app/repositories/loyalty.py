from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Business, LoyaltyAccount, PointsMovement, Reward


def active_rewards(db: Session) -> list[Reward]:
    return list(db.scalars(select(Reward).where(Reward.is_active.is_(True), Reward.stock > 0)).all())


def rewards_for_business(db: Session, business_id: int) -> list[Reward]:
    return list(db.scalars(select(Reward).where(Reward.business_id == business_id)).all())


def movements_for_business(db: Session, business_id: int) -> list[dict]:
    from app.models import Customer, Reservation, Offer
    rows = db.execute(
        select(PointsMovement, LoyaltyAccount.customer_id, Customer.full_name, Reservation.public_code, Offer.title)
        .join(LoyaltyAccount, LoyaltyAccount.id == PointsMovement.account_id)
        .join(Customer, Customer.id == LoyaltyAccount.customer_id)
        .outerjoin(Reservation, Reservation.public_code == PointsMovement.reference)
        .outerjoin(Offer, Offer.id == Reservation.offer_id)
        .where(LoyaltyAccount.business_id == business_id)
        .order_by(PointsMovement.created_at.desc())
        .limit(500)
    ).all()
    out = []
    for m, cid, customer_name, res_code, offer_title in rows:
        out.append({
            "id": m.id,
            "customer_id": cid,
            "customer_name": customer_name,
            "delta": m.delta,
            "reason": m.reason,
            "reference": m.reference,
            "reservation_code": res_code or m.reference,
            "offer_title": offer_title,
            "created_at": m.created_at,
        })
    return out
