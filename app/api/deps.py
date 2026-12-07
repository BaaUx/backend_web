from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, UnauthorizedError
from app.core.security import decode_access_token, decode_customer_token, decode_superadmin_token
from app.db.session import get_db
from app.db.base import utcnow
from app.models import Business, Customer, SuperAdmin, User
from app.repositories import businesses as business_repo
from app.repositories import customers as customer_repo
from app.repositories import users as user_repo

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise UnauthorizedError("Inicia sesión para continuar.")
    user_id = decode_access_token(credentials.credentials)
    user = user_repo.get_by_id(db, user_id)
    if not user or not user.is_active:
        raise UnauthorizedError("La cuenta no está disponible.")
    return user


def get_current_customer(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> Customer:
    if credentials is None:
        raise UnauthorizedError("Inicia sesión para continuar.")
    customer_id = decode_customer_token(credentials.credentials)
    customer = customer_repo.get_by_id(db, customer_id)
    if not customer or not customer.is_active:
        raise UnauthorizedError("La cuenta no está disponible.")
    return customer


def get_current_business(
    request: Request,
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> Business:
    business = business_repo.get_by_owner(db, user.id)
    if not business:
        raise NotFoundError("No encontramos el comercio de esta cuenta.")
    if business.is_demo:
        from app.core.errors import ForbiddenError
        if business.demo_expires_at and business.demo_expires_at < utcnow():
            raise ForbiddenError("La demostración finalizó. Contrata baaUx para continuar.")
        # The class demo still needs the counter flow: scanning a seeded QR and
        # confirming the pickup is allowed, everything else stays read-only.
        confirm_pickup = request.method == "POST" and "/confirm-pickup/" in request.url.path
        if request.method in {"POST", "PUT", "PATCH", "DELETE"} and not confirm_pickup:
            raise ForbiddenError("El modo demostración es de solo lectura. Contrata baaUx para operar.")
    return business


def get_push_actor(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> tuple[str, int]:
    """Resolve a merchant or customer session for web-push subscriptions."""
    if credentials is None:
        raise UnauthorizedError("Inicia sesión para continuar.")
    token = credentials.credentials
    try:
        user_id = decode_access_token(token)
        user = user_repo.get_by_id(db, user_id)
        if user and user.is_active:
            business = business_repo.get_by_owner(db, user.id)
            if business:
                return ("business", business.id)
    except UnauthorizedError:
        pass
    try:
        customer_id = decode_customer_token(token)
        customer = customer_repo.get_by_id(db, customer_id)
        if customer and customer.is_active:
            return ("customer", customer.id)
    except UnauthorizedError:
        pass
    raise UnauthorizedError("La sesión no es válida para suscribir notificaciones.")


def get_current_admin(business: Business = Depends(get_current_business)) -> Business:
    if not business.is_admin:
        raise UnauthorizedError("Esta cuenta no tiene permisos de administrador.")
    return business


def get_current_superadmin(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> SuperAdmin | Business:
    if credentials is None:
        raise UnauthorizedError("Inicia sesión para continuar.")
    try:
        admin_id = decode_superadmin_token(credentials.credentials)
        admin = db.get(SuperAdmin, admin_id)
        if admin and admin.is_active:
            return admin
    except UnauthorizedError:
        pass
    # Backward compatibility: legacy merchant admin keeps working.
    try:
        user_id = decode_access_token(credentials.credentials)
        user = db.get(User, user_id)
        business = db.scalar(select(Business).where(Business.owner_id == user_id)) if user else None
        if business and business.is_admin:
            return business
    except UnauthorizedError:
        pass
    raise UnauthorizedError("Se requiere una cuenta de superadministrador.")
