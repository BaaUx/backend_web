from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, UnauthorizedError
from app.core.security import create_customer_token, hash_password, verify_password
from app.models import Customer
from app.repositories import customers as customer_repo


def register(db: Session, payload) -> tuple[Customer, str]:
    if customer_repo.get_by_email(db, payload.email):
        raise ConflictError("Ya existe una cuenta con este correo.", "email_taken")
    try:
        customer = customer_repo.create(
            db,
            email=payload.email,
            password_hash=hash_password(payload.password),
            full_name=payload.full_name.strip(),
            phone=payload.phone,
            address=getattr(payload, "address", None),
            city=getattr(payload, "city", None),
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("No pudimos crear la cuenta. Intenta de nuevo.", "registration_failed") from exc
    return customer, create_customer_token(customer.id)


def update_profile(db: Session, customer: Customer, payload) -> Customer:
    customer.full_name = payload.full_name.strip()
    customer.phone = payload.phone
    customer.address = payload.address
    customer.city = payload.city
    db.commit()
    db.refresh(customer)
    return customer


def login(db: Session, payload) -> tuple[Customer, str]:
    customer = customer_repo.get_by_email(db, payload.email)
    if not customer or not verify_password(payload.password, customer.password_hash):
        raise UnauthorizedError("Correo o contraseña incorrectos.")
    if not customer.is_active:
        raise UnauthorizedError("Esta cuenta está desactivada.")
    return customer, create_customer_token(customer.id)