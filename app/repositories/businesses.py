from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Business


def get_by_owner(db: Session, owner_id: int) -> Business | None:
    return db.scalar(select(Business).where(Business.owner_id == owner_id))


def get_by_slug(db: Session, slug: str) -> Business | None:
    return db.scalar(select(Business).where(Business.slug == slug))


def slug_exists(db: Session, slug: str) -> bool:
    return db.scalar(select(Business.id).where(Business.slug == slug)) is not None


def create(db: Session, **values) -> Business:
    business = Business(**values)
    db.add(business)
    db.flush()
    return business
