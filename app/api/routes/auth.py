from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_business, get_current_user
from app.db.session import get_db
from app.models import Business, User
from app.schemas.auth import (
    LoginRequest,
    MeResponse,
    RegisterRequest,
    TokenResponse,
    UserOut,
)
from app.schemas.business import AccountUpdate
from app.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["Autenticación"])


def _token_response(user: User, business: Business, token: str) -> TokenResponse:
    return TokenResponse(
        access_token=token,
        user=UserOut(id=user.id, email=user.email, full_name=user.full_name),
        business=business,
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    user, business, token = auth_service.register(db, payload)
    return _token_response(user, business, token)


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user, business, token = auth_service.login(db, payload)
    return _token_response(user, business, token)


@router.get("/me", response_model=MeResponse)
def me(user: User = Depends(get_current_user), business: Business = Depends(get_current_business)):
    return MeResponse(
        user=UserOut(id=user.id, email=user.email, full_name=user.full_name),
        business=business,
    )


@router.patch("/account", response_model=UserOut)
def update_account(
    payload: AccountUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    updated = auth_service.update_account(db, user, payload)
    return UserOut(id=updated.id, email=updated.email, full_name=updated.full_name)
