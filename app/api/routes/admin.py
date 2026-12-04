from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, EmailStr, Field, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_superadmin, get_db
from app.core.errors import ConflictError, NotFoundError
from app.core.security import hash_password
from app.models import Branch, CommercialConfig, ContractRequest, Payment, Plan, Subscription
from app.utils.text import slugify
from app.models import AuditLog, Business, Customer, Offer, Reservation, User

router = APIRouter(prefix="/admin", tags=["Administración"])


class BusinessStatusIn(BaseModel):
    is_active: bool | None = None


class AssignPlanIn(BaseModel):
    business_id: int = Field(ge=1)
    plan_id: int = Field(ge=1)


class SubscriptionStatusIn(BaseModel):
    status: str = Field(pattern="^(trial|active|pending|expired|suspended|cancelled)$")


class SubscriptionPeriodIn(BaseModel):
    period: str = Field(pattern="^(monthly|annual)$")


class DemoExtendIn(BaseModel):
    days: int = Field(default=7, ge=1, le=3650)


class ContractStatusIn(BaseModel):
    status: str = Field(min_length=2, max_length=30)


@router.get("/overview")
def overview(_=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    return {
        "businesses": db.scalar(select(func.count(Business.id))) or 0,
        "customers": db.scalar(select(func.count(Customer.id))) or 0,
        "offers": db.scalar(select(func.count(Offer.id))) or 0,
        "reservations": db.scalar(select(func.count(Reservation.id))) or 0,
        "active_businesses": db.scalar(select(func.count(Business.id)).where(Business.is_active.is_(True))) or 0,
    }


@router.get("/businesses")
def businesses(_=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    rows = db.scalars(select(Business).order_by(Business.id)).all()
    return [
        {"id": b.id, "name": b.name, "slug": b.slug, "is_active": b.is_active, "is_admin": b.is_admin, "plan": b.plan}
        for b in rows
    ]


@router.patch("/businesses/{business_id}/status")
def toggle_business(business_id: int, payload: BusinessStatusIn, _=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    business = db.get(Business, business_id)
    if not business:
        raise NotFoundError("Comercio no encontrado.")
    business.is_active = payload.is_active if payload.is_active is not None else not business.is_active
    db.commit()
    return {"id": business.id, "is_active": business.is_active}


@router.get("/audit")
def audit_log(_=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    rows = db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(100)).all()
    return [
        {"id": a.id, "actor_user_id": a.actor_user_id, "business_id": a.business_id, "reservation_id": a.reservation_id, "action": a.action, "details": a.details, "created_at": a.created_at}
        for a in rows
    ]


@router.get("/reservations")
def all_reservations(_=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    rows = db.scalars(select(Reservation).order_by(Reservation.created_at.desc()).limit(200)).all()
    return [
        {"id": r.id, "code": r.public_code, "status": r.status, "quantity": r.quantity, "customer_name": r.customer_name, "created_at": r.created_at}
        for r in rows
    ]


class BusinessIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=150)
    owner_name: str = Field(min_length=2, max_length=180)
    owner_email: EmailStr
    owner_password: str = Field(min_length=8, max_length=72)
    category: str = Field(default="Frutería", max_length=60)
    colony: str = Field(default="Centro", max_length=120)
    city: str = Field(default="Mérida", max_length=120)


class BusinessEdit(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=2, max_length=150)
    category: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=1500)
    colony: str | None = Field(default=None, max_length=120)
    city: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, max_length=10)


class PlanIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    price_cents: int = Field(default=0, ge=0)
    interval_months: int = Field(default=1, ge=1)
    branch_limit: int = Field(default=1, ge=1)
    features: str | None = Field(default=None, max_length=1000)


@router.get("/summary")
def summary(_=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    total = db.scalar(select(func.count(Business.id))) or 0
    active = db.scalar(select(func.count(Business.id)).where(Business.is_active.is_(True))) or 0
    suspended = total - active
    branches = db.scalar(select(func.count(Branch.id))) or 0
    new_businesses = db.scalar(select(func.count(Business.id)).where(Business.created_at >= now - timedelta(days=30))) or 0
    plans = [
        {"name": row[0], "count": row[1]}
        for row in db.execute(select(Business.plan, func.count(Business.id)).group_by(Business.plan)).all()
    ]
    active_subs = db.scalar(select(func.count(Subscription.id)).where(Subscription.status == "active")) or 0
    expired_subs = db.scalar(select(func.count(Subscription.id)).where(Subscription.expires_at < now)) or 0
    upcoming = db.scalar(select(func.count(Subscription.id)).where(Subscription.expires_at.between(now, now + timedelta(days=30)))) or 0
    return {
        "total_businesses": total, "active_businesses": active, "suspended_businesses": suspended,
        "total_branches": branches, "new_businesses_30d": new_businesses, "plans": plans,
        "active_subscriptions": active_subs, "expired_subscriptions": expired_subs,
        "upcoming_renewals": upcoming,
    }


@router.post("/businesses", status_code=status.HTTP_201_CREATED)
def create_business(payload: BusinessIn, _=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    if db.scalar(select(User.id).where(User.email == payload.owner_email.lower().strip())):
        raise ConflictError("Ya existe una cuenta con ese correo.", "email_taken")
    owner = User(email=payload.owner_email.lower().strip(), password_hash=hash_password(payload.owner_password), full_name=payload.owner_name)
    db.add(owner); db.flush()
    slug_base = slugify(payload.name)
    slug = slug_base
    suffix = 1
    while db.scalar(select(Business.id).where(Business.slug == slug)):
        suffix += 1; slug = f"{slug_base}-{suffix}"
    business = Business(owner_id=owner.id, name=payload.name.strip(), slug=slug, category=payload.category,
                        colony=payload.colony, city=payload.city, plan="pro", is_active=True)
    db.add(business); db.flush()
    db.add(Branch(business_id=business.id, name="Sucursal principal", slug=f"{slug}-principal", is_active=True, is_default=True))
    plan = db.scalar(select(Plan).where(Plan.is_active.is_(True)).order_by(Plan.id))
    db.add(Subscription(business_id=business.id, plan_id=plan.id if plan else None, status="active"))
    db.commit()
    return {"id": business.id, "name": business.name, "slug": business.slug, "is_active": True}


@router.get("/businesses/{business_id}")
def business_detail(business_id: int, _=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    business = db.get(Business, business_id)
    if not business:
        raise NotFoundError("Comercio no encontrado.")
    branches = db.query(Branch).filter(Branch.business_id == business.id).all()
    sub = db.scalar(select(Subscription).where(Subscription.business_id == business.id))
    plan = db.get(Plan, sub.plan_id) if sub and sub.plan_id else None
    return {
        "id": business.id, "name": business.name, "slug": business.slug, "category": business.category,
        "description": business.description, "colony": business.colony, "city": business.city,
        "phone": business.phone, "is_active": business.is_active, "plan": business.plan,
        "created_at": business.created_at,
        "branches": [{"id": b.id, "name": b.name, "is_active": b.is_active, "city": b.city} for b in branches],
        "subscription": {"status": sub.status if sub else None, "expires_at": sub.expires_at if sub else None, "plan": plan.name if plan else None},
        "offers": db.scalar(select(func.count(Offer.id)).where(Offer.business_id == business.id)) or 0,
        "reservations": db.scalar(select(func.count(Reservation.id)).join(Offer, Offer.id == Reservation.offer_id).where(Offer.business_id == business.id)) or 0,
    }


@router.patch("/businesses/{business_id}")
def edit_business(business_id: int, payload: BusinessEdit, _=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    business = db.get(Business, business_id)
    if not business:
        raise NotFoundError("Comercio no encontrado.")
    for field, value in payload.model_dump(exclude_none=True).items():
        setattr(business, field, value)
    db.commit()
    return {"id": business.id, "name": business.name, "slug": business.slug, "is_active": business.is_active}


@router.get("/plans")
def plans(_=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    rows = db.scalars(select(Plan).order_by(Plan.id)).all()
    return [
        {"id": p.id, "name": p.name, "description": p.description, "price_cents": p.price_cents,
         "interval_months": p.interval_months, "branch_limit": p.branch_limit, "features": p.features, "is_active": p.is_active}
        for p in rows
    ]


@router.post("/plans", status_code=status.HTTP_201_CREATED)
def create_plan(payload: PlanIn, _=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    plan = Plan(**payload.model_dump())
    db.add(plan); db.commit(); db.refresh(plan)
    return {"id": plan.id, "name": plan.name, "price_cents": plan.price_cents}


@router.patch("/plans/{plan_id}")
def edit_plan(plan_id: int, payload: PlanIn, _=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    plan = db.get(Plan, plan_id)
    if not plan:
        raise NotFoundError("Plan no encontrado.")
    for field, value in payload.model_dump().items():
        setattr(plan, field, value)
    db.commit()
    return {"id": plan.id, "name": plan.name, "price_cents": plan.price_cents}


@router.post("/plans/assign")
def assign_plan(payload: AssignPlanIn, _=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    business_id = payload.business_id
    plan_id = payload.plan_id
    business = db.get(Business, business_id)
    plan = db.get(Plan, plan_id)
    if not business or not plan:
        raise NotFoundError("Comercio o plan no encontrado.")
    sub = db.scalar(select(Subscription).where(Subscription.business_id == business_id))
    if not sub:
        sub = Subscription(business_id=business_id)
        db.add(sub)
    sub.plan_id = plan_id
    sub.status = "active"
    from datetime import datetime, timedelta, timezone
    sub.starts_at = datetime.now(timezone.utc)
    sub.expires_at = sub.starts_at + timedelta(days=30 * plan.interval_months)
    business.plan = "pro" if plan.name != "Demo" else "free"
    db.commit()
    return {"business_id": business_id, "plan_id": plan_id, "expires_at": sub.expires_at}


class CommercialIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    monthly_price_cents: int = Field(ge=0)
    annual_price_cents: int = Field(ge=0)
    extra_branch_monthly_cents: int = Field(ge=0)
    extra_branch_annual_cents: int = Field(ge=0)
    trial_days: int = Field(ge=1, le=365)
    demo_enabled: bool = True
    is_available: bool = True
    title: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=1500)
    terms: str | None = Field(default=None, max_length=2000)


class PaymentIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    business_id: int
    amount_cents: int = Field(ge=0)
    concept: str = Field(min_length=2, max_length=120)
    reference: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=1000)
    extra_branches: int = Field(default=0, ge=0)


def _commercial_out(cfg):
    return {k: getattr(cfg, k) for k in [
        "id", "monthly_price_cents", "annual_price_cents", "extra_branch_monthly_cents",
        "extra_branch_annual_cents", "trial_days", "demo_enabled", "is_available",
        "title", "description", "terms", "updated_at",
    ]}


@router.get("/commercial")
def get_commercial(_=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    cfg = db.get(CommercialConfig, 1)
    if not cfg:
        raise NotFoundError("Configuración comercial no encontrada.")
    return _commercial_out(cfg)


@router.patch("/commercial")
def set_commercial(payload: CommercialIn, _=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    cfg = db.get(CommercialConfig, 1)
    if not cfg:
        cfg = CommercialConfig(id=1)
        db.add(cfg)
    for field, value in payload.model_dump().items():
        setattr(cfg, field, value)
    db.commit(); db.refresh(cfg)
    return _commercial_out(cfg)


@router.get("/payments")
def payments(_=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    rows = db.scalars(select(Payment).order_by(Payment.created_at.desc()).limit(200)).all()
    return [{"id": p.id, "business_id": p.business_id, "amount_cents": p.amount_cents,
             "concept": p.concept, "status": p.status, "reference": p.reference,
             "notes": p.notes, "created_at": p.created_at} for p in rows]


@router.post("/payments", status_code=status.HTTP_201_CREATED)
def register_payment(payload: PaymentIn, admin=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    business = db.get(Business, payload.business_id)
    if not business:
        raise NotFoundError("Comercio no encontrado.")
    payment = Payment(
        business_id=payload.business_id,
        amount_cents=payload.amount_cents,
        concept=payload.concept,
        reference=payload.reference,
        notes=payload.notes,
        confirmed_by=getattr(admin, "owner_id", None),
    )
    db.add(payment)
    sub = db.scalar(select(Subscription).where(Subscription.business_id == payload.business_id))
    if sub:
        payment.subscription_id = sub.id
        sub.status = "active"
        if payload.extra_branches:
            sub.extra_branches_authorized += payload.extra_branches
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        months = 12 if sub.period == "annual" else 1
        sub.expires_at = now + timedelta(days=30 * months)
        sub.next_renewal_at = sub.expires_at
    db.commit()
    return {"id": payment.id, "status": payment.status, "amount_cents": payment.amount_cents}


@router.get("/subscriptions")
def subscriptions(_=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    rows = db.scalars(select(Subscription).order_by(Subscription.id)).all()
    return [{"id": s.id, "business_id": s.business_id, "status": s.status, "period": s.period,
             "price_cents": s.price_cents, "extra_branches_authorized": s.extra_branches_authorized,
             "starts_at": s.starts_at, "expires_at": s.expires_at, "next_renewal_at": s.next_renewal_at} for s in rows]


@router.post("/subscriptions/{subscription_id}/status")
def set_subscription_status(subscription_id: int, payload: SubscriptionStatusIn, _=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    sub = db.get(Subscription, subscription_id)
    if not sub:
        raise NotFoundError("Suscripción no encontrada.")
    new_status = payload.status
    from datetime import datetime, timedelta, timezone
    sub.status = new_status
    if new_status == "active":
        months = 12 if sub.period == "annual" else 1
        sub.expires_at = datetime.now(timezone.utc) + timedelta(days=30 * months)
        sub.next_renewal_at = sub.expires_at
    db.commit()
    return {"id": sub.id, "status": sub.status, "expires_at": sub.expires_at, "next_renewal_at": sub.next_renewal_at}


@router.post("/subscriptions/{subscription_id}/period")
def set_subscription_period(subscription_id: int, payload: SubscriptionPeriodIn, _=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    sub = db.get(Subscription, subscription_id)
    if not sub:
        raise NotFoundError("Suscripción no encontrada.")
    period = payload.period
    cfg = db.get(CommercialConfig, 1)
    sub.period = period
    sub.price_cents = cfg.annual_price_cents if period == "annual" else cfg.monthly_price_cents
    from datetime import datetime, timedelta, timezone
    sub.expires_at = datetime.now(timezone.utc) + timedelta(days=365 if period == "annual" else 30)
    sub.next_renewal_at = sub.expires_at
    db.commit()
    return {"id": sub.id, "period": sub.period, "price_cents": sub.price_cents, "expires_at": sub.expires_at}


@router.post("/demo/{business_id}/extend")
def extend_demo(business_id: int, payload: DemoExtendIn, _=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    business = db.get(Business, business_id)
    if not business or not business.is_demo:
        raise NotFoundError("Cuenta Demo no encontrada.")
    from datetime import datetime, timedelta, timezone
    days = payload.days
    business.demo_expires_at = (business.demo_expires_at or datetime.now(timezone.utc)) + timedelta(days=days)
    db.commit()
    return {"id": business.id, "demo_expires_at": business.demo_expires_at}


@router.get("/contract-requests")
def contract_requests(_=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    rows = db.scalars(select(ContractRequest).order_by(ContractRequest.created_at.desc()).limit(200)).all()
    return [{"id": r.id, "business_name": r.business_name, "contact_name": r.contact_name,
             "email": r.email, "period": r.period, "extra_branches": r.extra_branches,
             "status": r.status, "notes": r.notes, "created_at": r.created_at} for r in rows]


@router.post("/contract-requests/{request_id}/status")
def set_contract_status(request_id: int, payload: ContractStatusIn, _=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    item = db.get(ContractRequest, request_id)
    if not item:
        raise NotFoundError("Solicitud no encontrada.")
    item.status = payload.status
    db.commit()
    return {"id": item.id, "status": item.status}


@router.get("/demo")
def demo_accounts(_=Depends(get_current_superadmin), db: Session = Depends(get_db)):
    rows = db.scalars(select(Business).where(Business.is_demo.is_(True))).all()
    return [{"id": b.id, "name": b.name, "slug": b.slug, "is_active": b.is_active, "demo_expires_at": b.demo_expires_at} for b in rows]

