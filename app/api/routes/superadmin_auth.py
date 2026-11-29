from fastapi import APIRouter, Depends
from pydantic import BaseModel, EmailStr, Field, ConfigDict
from sqlalchemy.orm import Session

from app.api.deps import get_current_superadmin, get_db
from app.core.errors import UnauthorizedError
from app.core.security import create_superadmin_token, verify_password
from app.models import SuperAdmin

router = APIRouter(prefix="/superadmin/auth", tags=["Superadministrador"])


class SuperAdminLogin(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    password: str = Field(min_length=1, max_length=72)


@router.post("/login")
def login(payload: SuperAdminLogin, db: Session = Depends(get_db)):
    admin = db.query(SuperAdmin).filter(SuperAdmin.email == payload.email.lower().strip()).first()
    if not admin or not verify_password(payload.password, admin.password_hash):
        raise UnauthorizedError("Credenciales incorrectas.")
    if not admin.is_active:
        raise UnauthorizedError("Esta cuenta está desactivada.")
    return {
        "access_token": create_superadmin_token(admin.id),
        "admin": {"id": admin.id, "email": admin.email, "full_name": admin.full_name},
    }


@router.get("/me")
def me(admin=Depends(get_current_superadmin)):
    return {"id": admin.id, "email": admin.email, "full_name": admin.full_name, "type": "superadmin"}
