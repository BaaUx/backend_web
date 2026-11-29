from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Business, LoyaltyAccount, PointsMovement, Reward


def active_rewards(db: Session) -> list[Reward]:
    return list(db.scalars(select(Reward).where(Reward.is_active.is_(True), Reward.stock > 0)).all())


def rewards_for_business(db: Session, business_id: int) -> list[Reward]:
    return list(db.scalars(select(Reward).where(Reward.business_id == business_id)).all())


def movements_for_business(db: Session, business_id: int) -> list[dict]:
    rows = db.execute(
        select(PointsMovement, LoyaltyAccount.customer_id)
        .join(LoyaltyAccount, LoyaltyAccount.id == PointsMovement.account_id)
        .where(LoyaltyAccount.business_id == business_id)
        .order_by(PointsMovement.created_at.desc())
        .limit(200)
    ).all()
    return [
        {"id": m.id, "customer_id": cid, "delta": m.delta, "reason": m.reason, "reference": m.reference, "created_at": m.created_at}
        for m, cid in rows
    ]
