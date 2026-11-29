import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel, EmailStr, Field, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_customer, get_db
from app.core.config import settings
from app.core.errors import UnauthorizedError
from app.core.security import hash_password
from app.models import Customer
from app.repositories import customers as customer_repo
from app.schemas.auth import LoginRequest
from app.schemas.customer import CustomerLoginRequest, CustomerOut, CustomerProfileUpdate, CustomerRegisterRequest, CustomerTokenResponse
from app.services import customer_auth as customer_auth_service

router = APIRouter(prefix="/customer/auth", tags=["Cliente - autenticación"])


@router.post("/register", response_model=CustomerTokenResponse, status_code=201)
def register(payload: CustomerRegisterRequest, db: Session = Depends(get_db)) -> CustomerTokenResponse:
    customer, token = customer_auth_service.register(db, payload)
    return CustomerTokenResponse(
        access_token=token,
        customer=CustomerOut(id=customer.id, email=customer.email, full_name=customer.full_name, phone=customer.phone),
    )


@router.post("/login", response_model=CustomerTokenResponse)
def login(payload: CustomerLoginRequest, db: Session = Depends(get_db)) -> CustomerTokenResponse:
    customer, token = customer_auth_service.login(db, payload)
    return CustomerTokenResponse(
        access_token=token,
        customer=CustomerOut(id=customer.id, email=customer.email, full_name=customer.full_name, phone=customer.phone),
    )


def _out(customer) -> CustomerOut:
    return CustomerOut(
        id=customer.id,
        email=customer.email,
        full_name=customer.full_name,
        phone=customer.phone,
        address=customer.address,
        city=customer.city,
    )


class ResetRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr


class ResetConfirm(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    token: str
    new_password: str = Field(min_length=8, max_length=72)


@router.post("/reset-request")
def reset_request(payload: ResetRequest, db: Session = Depends(get_db)):
    customer = customer_repo.get_by_email(db, payload.email)
    if not customer:
        return {"message": "Si la cuenta existe, recibirás instrucciones."}
    token = secrets.token_urlsafe(24)
    customer.reset_token = token
    customer.reset_expires = datetime.now(timezone.utc) + timedelta(hours=1)
    db.commit()
    response = {"message": "Si la cuenta existe, recibirás instrucciones."}
    if settings.environment == "development":
        # Local demo only: without SMTP we hand the token to the caller.
        response["token"] = token
        response["message"] = "Modo desarrollo: guarda este token para restablecer tu contraseña."
    return response


@router.post("/reset")
def reset_password(payload: ResetConfirm, db: Session = Depends(get_db)):
    customer = db.scalar(select(Customer).where(Customer.reset_token == payload.token))
    if not customer or not customer.reset_expires or customer.reset_expires < datetime.now(timezone.utc):
        raise UnauthorizedError("El enlace expiró o no es válido.")
    customer.password_hash = hash_password(payload.new_password)
    customer.reset_token = None
    customer.reset_expires = None
    db.commit()
    return {"message": "Contraseña actualizada."}
@router.get("/me", response_model=CustomerOut)
def me(customer=Depends(get_current_customer)) -> CustomerOut:
    return _out(customer)


@router.patch("/me", response_model=CustomerOut)
def update_me(
    payload: CustomerProfileUpdate,
    customer=Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> CustomerOut:
    return _out(customer_auth_service.update_profile(db, customer, payload))