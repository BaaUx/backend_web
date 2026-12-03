import json
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_business, get_current_customer, get_db
from app.models import Business, Customer
from app.services import notifications as svc

router = APIRouter(tags=["Notificaciones"])


def _out(n):
    return {
        "id": n.id,
        "type": n.type,
        "title": n.title,
        "body": n.body,
        "data": json.loads(n.data) if n.data else None,
        "read_at": n.read_at,
        "created_at": n.created_at,
    }


@router.get("/customer/notifications")
def customer_notifications(customer: Customer = Depends(get_current_customer), db: Session = Depends(get_db)):
    return [_out(n) for n in svc.list_for_customer(db, customer.id)]


@router.get("/customer/notifications/unread-count")
def customer_unread(customer: Customer = Depends(get_current_customer), db: Session = Depends(get_db)):
    return {"count": svc.unread_count(db, customer_id=customer.id)}


@router.post("/customer/notifications/{notification_id}/read")
def customer_read(notification_id: int, customer: Customer = Depends(get_current_customer), db: Session = Depends(get_db)):
    return {"ok": svc.mark_read(db, notification_id, customer_id=customer.id)}


@router.post("/customer/notifications/read-all")
def customer_read_all(customer: Customer = Depends(get_current_customer), db: Session = Depends(get_db)):
    return {"updated": svc.mark_all_read(db, customer_id=customer.id)}


@router.get("/business/notifications")
def business_notifications(business: Business = Depends(get_current_business), db: Session = Depends(get_db)):
    return [_out(n) for n in svc.list_for_business(db, business.id)]


@router.get("/business/notifications/unread-count")
def business_unread(business: Business = Depends(get_current_business), db: Session = Depends(get_db)):
    return {"count": svc.unread_count(db, business_id=business.id)}


@router.post("/business/notifications/{notification_id}/read")
def business_read(notification_id: int, business: Business = Depends(get_current_business), db: Session = Depends(get_db)):
    return {"ok": svc.mark_read(db, notification_id, business_id=business.id)}


@router.post("/business/notifications/read-all")
def business_read_all(business: Business = Depends(get_current_business), db: Session = Depends(get_db)):
    return {"updated": svc.mark_all_read(db, business_id=business.id)}
