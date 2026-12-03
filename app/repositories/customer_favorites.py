from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CustomerFavorite, Offer


def list_offer_public_ids(db: Session, customer_id: int) -> list[str]:
    rows = db.scalars(
        select(Offer.public_id)
        .join(CustomerFavorite, CustomerFavorite.offer_id == Offer.id)
        .where(CustomerFavorite.customer_id == customer_id)
        .order_by(CustomerFavorite.created_at.desc())
    ).all()
    return list(rows)


def get_by_customer_and_offer(db: Session, customer_id: int, offer_id: int) -> CustomerFavorite | None:
    return db.scalar(
        select(CustomerFavorite).where(
            CustomerFavorite.customer_id == customer_id,
            CustomerFavorite.offer_id == offer_id,
        )
    )


def add(db: Session, customer_id: int, offer_id: int) -> CustomerFavorite:
    fav = CustomerFavorite(customer_id=customer_id, offer_id=offer_id)
    db.add(fav)
    db.flush()
    return fav


def remove(db: Session, favorite: CustomerFavorite) -> None:
    db.delete(favorite)
    db.flush()
