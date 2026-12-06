from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, UnauthorizedError
from app.core.security import create_access_token, hash_password, verify_password
from app.models import Business, User
from app.repositories import businesses as business_repo
from app.repositories import users as user_repo
from app.schemas.auth import LoginRequest, RegisterRequest
from app.schemas.business import AccountUpdate, BusinessUpdate
from app.utils.text import slugify


def register(db: Session, payload: RegisterRequest) -> tuple[User, Business, str]:
    if user_repo.get_by_email(db, payload.email):
        raise ConflictError("Ya existe una cuenta con este correo.", "email_taken")

    base_slug = slugify(payload.business_name)
    slug = base_slug
    suffix = 1
    while business_repo.slug_exists(db, slug):
        suffix += 1
        slug = f"{base_slug}-{suffix}"

    try:
        user = user_repo.create(
            db,
            email=payload.email,
            password_hash=hash_password(payload.password),
            full_name=payload.full_name.strip(),
        )
        business = business_repo.create(
            db,
            owner_id=user.id,
            name=payload.business_name.strip(),
            slug=slug,
            category=payload.category.strip() or "Frutería",
            colony=payload.colony.strip(),
            phone=payload.phone,
            plan="pro",
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("No pudimos crear la cuenta. Intenta de nuevo.", "registration_failed") from exc

    return user, business, create_access_token(user.id)


def login(db: Session, payload: LoginRequest) -> tuple[User, Business, str]:
    user = user_repo.get_by_email(db, payload.email)
    if not user or not verify_password(payload.password, user.password_hash):
        raise UnauthorizedError("Correo o contraseña incorrectos.")
    if not user.is_active:
        raise UnauthorizedError("Esta cuenta está desactivada.")
    business = business_repo.get_by_owner(db, user.id)
    if not business:
        raise UnauthorizedError("La cuenta no tiene un comercio asociado.")
    return user, business, create_access_token(user.id)


def update_business(db: Session, business: Business, payload: BusinessUpdate) -> Business:
    data = payload.model_dump(exclude_unset=True)
    if "name" in data and data["name"]:
        data["name"] = data["name"].strip()
    if "opens_at" in data or "closes_at" in data:
        opens_at = data.get("opens_at", business.opens_at)
        closes_at = data.get("closes_at", business.closes_at)
        if bool(opens_at) != bool(closes_at):
            raise ConflictError("Define la hora de apertura y cierre juntas.", "invalid_hours")
        if opens_at and closes_at and closes_at <= opens_at:
            raise ConflictError(
                "La hora de cierre debe ser posterior a la de apertura.", "invalid_hours"
            )
    for field, value in data.items():
        setattr(business, field, value)
    db.commit()
    db.refresh(business)
    return business


def update_account(db: Session, user: User, payload: AccountUpdate) -> User:
    data = payload.model_dump(exclude_unset=True)
    if "full_name" in data and data["full_name"]:
        user.full_name = data["full_name"].strip()

    new_password = data.get("new_password")
    if new_password:
        current = data.get("current_password")
        if not current or not verify_password(current, user.password_hash):
            raise UnauthorizedError("La contraseña actual no coincide.")
        user.password_hash = hash_password(new_password)

    db.commit()
    db.refresh(user)
    return user
