from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Customer


def get_by_email(db: Session, email: str) -> Customer | None:
    return db.scalar(select(Customer).where(Customer.email == email.lower().strip()))


def get_by_id(db: Session, customer_id: int) -> Customer | None:
    return db.get(Customer, customer_id)


def create(db: Session, *, email: str, password_hash: str, full_name: str, phone: str | None, address: str | None = None, city: str | None = None) -> Customer:
    customer = Customer(
        email=email.lower().strip(),
        password_hash=password_hash,
        full_name=full_name.strip(),
        phone=phone,
        address=address,
        city=city,
    )
    db.add(customer)
    db.flush()
    return customer