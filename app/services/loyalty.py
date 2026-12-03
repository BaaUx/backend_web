from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError
from app.models import Business, Customer, LoyaltyAccount, PointsMovement, Reward, RewardRedemption
from app.utils.text import short_code


def account_for(db: Session, customer_id: int, business_id: int) -> LoyaltyAccount:
    account = db.scalar(
        select(LoyaltyAccount).where(
            LoyaltyAccount.customer_id == customer_id,
            LoyaltyAccount.business_id == business_id,
        )
    )
    if not account:
        account = LoyaltyAccount(customer_id=customer_id, business_id=business_id, points=0)
        db.add(account)
        db.flush()
    return account


def move(db: Session, customer_id: int, business: Business, delta: int, reason: str, reference: str | None = None) -> None:
    if not business.loyalty_enabled:
        return
    account = account_for(db, customer_id, business.id)
    account.points = max(0, account.points + delta)
    db.add(PointsMovement(account_id=account.id, delta=delta, reason=reason, reference=reference))


def points_for_offer(business: Business, amount_cents: int, offer=None) -> int:
    if not business.loyalty_enabled:
        return 0
    if offer is not None and not getattr(offer, "points_enabled", True):
        return 0
    if offer is not None and getattr(offer, "points_award", 0) > 0:
        return int(offer.points_award)
    return business.points_per_purchase + (amount_cents // 100) * business.points_per_currency


def award_for_pickup(db: Session, customer_id: int, business: Business, amount_cents: int, reference: str, offer=None) -> int:
    if not business.loyalty_enabled or customer_id is None:
        return 0
    points = points_for_offer(business, amount_cents, offer)
    if points <= 0:
        return 0
    existing = db.scalar(
        select(PointsMovement.id).join(LoyaltyAccount, LoyaltyAccount.id == PointsMovement.account_id)
        .where(
            LoyaltyAccount.customer_id == customer_id,
            LoyaltyAccount.business_id == business.id,
            PointsMovement.reason == "compra",
            PointsMovement.reference == reference,
        )
    )
    if existing:
        return 0
    move(db, customer_id, business, points, "compra", reference)
    return points


def reserve_redeem_for_reservation(db: Session, customer_id: int, business: Business, points: int, reference: str) -> None:
    if points <= 0 or customer_id is None:
        return
    existing = db.scalar(
        select(PointsMovement.id).join(LoyaltyAccount, LoyaltyAccount.id == PointsMovement.account_id)
        .where(
            LoyaltyAccount.customer_id == customer_id,
            LoyaltyAccount.business_id == business.id,
            PointsMovement.reason == "canje_reserva",
            PointsMovement.reference == reference,
        )
    )
    if existing:
        return
    account = account_for(db, customer_id, business.id)
    if account.points < points:
        raise ConflictError("No tienes suficientes puntos para este canje.", "insufficient_points")
    account.points -= points
    db.add(PointsMovement(account_id=account.id, delta=-points, reason="canje_reserva", reference=reference))


def refund_redeem_for_reservation(db: Session, customer_id: int, business: Business, points: int, reference: str) -> None:
    if points <= 0 or customer_id is None:
        return
    existing = db.scalar(
        select(PointsMovement.id).join(LoyaltyAccount, LoyaltyAccount.id == PointsMovement.account_id)
        .where(
            LoyaltyAccount.customer_id == customer_id,
            LoyaltyAccount.business_id == business.id,
            PointsMovement.reason == "devolucion_canje",
            PointsMovement.reference == reference,
        )
    )
    if existing:
        return
    # only refund if there was a reserve
    reserved = db.scalar(
        select(PointsMovement.id).join(LoyaltyAccount, LoyaltyAccount.id == PointsMovement.account_id)
        .where(
            LoyaltyAccount.customer_id == customer_id,
            LoyaltyAccount.business_id == business.id,
            PointsMovement.reason == "canje_reserva",
            PointsMovement.reference == reference,
        )
    )
    if not reserved:
        return
    account = account_for(db, customer_id, business.id)
    account.points += points
    db.add(PointsMovement(account_id=account.id, delta=points, reason="devolucion_canje", reference=reference))


def reverse_for_cancellation(db: Session, customer_id: int, business: Business, amount_cents: int, reference: str, offer=None) -> None:
    if not business.loyalty_enabled or customer_id is None:
        return
    existing = db.scalar(
        select(PointsMovement.id).join(LoyaltyAccount, LoyaltyAccount.id == PointsMovement.account_id)
        .where(
            LoyaltyAccount.customer_id == customer_id,
            LoyaltyAccount.business_id == business.id,
            PointsMovement.reason == "cancelacion",
            PointsMovement.reference == reference,
        )
    )
    if existing:
        return
    if offer is not None and getattr(offer, "points_award", 0) > 0 and getattr(offer, "points_enabled", True):
        points = int(offer.points_award)
    else:
        points = business.points_per_purchase + (amount_cents // 100) * business.points_per_currency
    if points > 0:
        move(db, customer_id, business, -points, "cancelacion", reference)


def balances(db: Session, customer_id: int) -> list[dict]:
    rows = db.execute(
        select(LoyaltyAccount, Business.name, Business.slug)
        .join(Business, Business.id == LoyaltyAccount.business_id)
        .where(LoyaltyAccount.customer_id == customer_id)
    ).all()
    return [{"business_id": a.business_id, "business_name": name, "business_slug": slug, "points": a.points} for a, name, slug in rows]


def movements(db: Session, customer_id: int, business_id: int) -> list[dict]:
    rows = db.execute(
        select(PointsMovement, PointsMovement.created_at)
        .join(LoyaltyAccount, LoyaltyAccount.id == PointsMovement.account_id)
        .where(LoyaltyAccount.customer_id == customer_id, LoyaltyAccount.business_id == business_id)
        .order_by(PointsMovement.created_at.desc())
    ).all()
    return [{"id": m.id, "delta": m.delta, "reason": m.reason, "reference": m.reference, "created_at": m.created_at} for m, _ in rows]


def create_reward(db: Session, business_id: int, name: str, points_cost: int, stock: int, description: str | None = None):
    reward = Reward(business_id=business_id, name=name, points_cost=points_cost, stock=stock, description=description)
    db.add(reward)
    db.commit()
    db.refresh(reward)
    return reward


def redeem_reward(db: Session, reward_id: int, customer_id: int) -> RewardRedemption:
    reward = db.get(Reward, reward_id)
    if not reward or not reward.is_active:
        raise NotFoundError("Esta recompensa no está disponible.")
    if reward.stock <= 0:
        raise ConflictError("Esta recompensa se agotó.", "reward_sold_out")
    account = account_for(db, customer_id, reward.business_id)
    if account.points < reward.points_cost:
        raise ConflictError("No tienes suficientes puntos.", "insufficient_points")
    business = db.get(Business, reward.business_id)
    move(db, customer_id, business, -reward.points_cost, "canje", reward.name)
    reward.stock -= 1
    code = short_code(6).upper()
    redemption = RewardRedemption(reward_id=reward.id, customer_id=customer_id, code=code)
    db.add(redemption)
    db.commit()
    db.refresh(redemption)
    return redemption
