from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_business, get_current_superadmin, get_db
from app.core.errors import NotFoundError
from app.models import Branch, Subscription
from app.core.errors import ConflictError
from app.utils.text import slugify

router = APIRouter(tags=["Sucursales"])


class BranchIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=100)
    address: str | None = Field(default=None, max_length=250)
    colony: str | None = Field(default=None, max_length=120)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, max_length=10)
    hours: str | None = Field(default=None, max_length=255)


class BranchStatusIn(BaseModel):
    is_active: bool | None = None


def _out(b: Branch):
    return {
        "id": b.id, "business_id": b.business_id, "name": b.name, "slug": b.slug,
        "address": b.address, "colony": b.colony, "city": b.city, "state": b.state,
        "phone": b.phone, "hours": b.hours, "is_active": b.is_active,
        "is_default": b.is_default, "created_at": b.created_at,
    }


@router.get("/business/branches")
def my_branches(business=Depends(get_current_business), db: Session = Depends(get_db)):
    rows = db.query(Branch).filter(Branch.business_id == business.id).order_by(Branch.id).all()
    return [_out(b) for b in rows]


@router.post("/business/branches", status_code=status.HTTP_201_CREATED)
def create_branch(payload: BranchIn, business=Depends(get_current_business), db: Session = Depends(get_db)):
    count = db.query(Branch).filter(Branch.business_id == business.id).count()
    subscription = db.scalar(select(Subscription).where(Subscription.business_id == business.id))
    allowed = 1 + (subscription.extra_branches_authorized if subscription else 0)
    if count >= allowed:
        raise ConflictError(
            "Tu suscripción incluye una sucursal. Contrata sucursales adicionales para crear más.",
            "branch_limit",
        )
    slug_base = slugify(f"{business.slug}-{payload.name}")
    slug = slug_base
    suffix = 1
    while db.scalar(select(Branch.id).where(Branch.business_id == business.id, Branch.slug == slug)):
        suffix += 1
        slug = f"{slug_base}-{suffix}"
    branch = Branch(business_id=business.id, slug=slug, **payload.model_dump())
    db.add(branch)
    db.commit()
    db.refresh(branch)
    return _out(branch)


@router.patch("/business/branches/{branch_id}")
def update_branch(branch_id: int, payload: BranchIn, business=Depends(get_current_business), db: Session = Depends(get_db)):
    branch = db.get(Branch, branch_id)
    if not branch or branch.business_id != business.id:
        raise NotFoundError("Sucursal no encontrada.")
    for field, value in payload.model_dump().items():
        setattr(branch, field, value)
    db.commit()
    db.refresh(branch)
    return _out(branch)


@router.post("/business/branches/{branch_id}/status")
def toggle_branch(branch_id: int, payload: BranchStatusIn, business=Depends(get_current_business), db: Session = Depends(get_db)):
    branch = db.get(Branch, branch_id)
    if not branch or branch.business_id != business.id:
        raise NotFoundError("Sucursal no encontrada.")
    branch.is_active = payload.is_active if payload.is_active is not None else not branch.is_active
    db.commit()
    return _out(branch)


@router.get("/superadmin/branches")
def all_branches(_=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    rows = db.query(Branch).order_by(Branch.id).limit(200).all()
    return [_out(b) for b in rows]
