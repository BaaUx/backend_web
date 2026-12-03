from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_admin, get_current_business
from app.db.session import get_db
from app.models import Business
from app.schemas.common import Page
from app.schemas.reservation import ReservationOut, ReservationStatusUpdate
from app.services import reservations as reservation_service

router = APIRouter(prefix="/reservations", tags=["Reservas"])


@router.get("", response_model=Page[ReservationOut])
def list_reservations(
    status_filter: str | None = Query(default=None, alias="status"),
    q: str | None = None,
    offer_id: int | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    business: Business = Depends(get_current_business),
    db: Session = Depends(get_db),
):
    return reservation_service.list_reservations(
        db,
        business.id,
        status=status_filter,
        q=q,
        offer_id=offer_id,
        page=page,
        page_size=page_size,
    )


@router.get("/lookup", response_model=list[ReservationOut])
def lookup_reservations(
    q: str = Query(..., min_length=1),
    business: Business = Depends(get_current_business),
    db: Session = Depends(get_db),
):
    return reservation_service.lookup_for_business(db, business, q)


@router.get("/{reservation_id}", response_model=ReservationOut)
def get_reservation(
    reservation_id: int,
    business: Business = Depends(get_current_business),
    db: Session = Depends(get_db),
):
    return reservation_service.get_reservation(db, business.id, reservation_id)


@router.post("/{reservation_id}/correct-delivery", response_model=ReservationOut)
def correct_delivery(
    reservation_id: int,
    admin: Business = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    return reservation_service.correct_delivery(db, admin, reservation_id)


@router.post("/confirm-pickup/{code}", response_model=ReservationOut)
def confirm_pickup_by_code(
    code: str,
    business: Business = Depends(get_current_business),
    db: Session = Depends(get_db),
):
    return reservation_service.confirm_pickup(db, business, code)


@router.post("/{reservation_id}/redeem", response_model=ReservationOut)
def redeem_reservation(
    reservation_id: int,
    business: Business = Depends(get_current_business),
    db: Session = Depends(get_db),
):
    reservation = reservation_service.get_reservation(db, business.id, reservation_id)
    return reservation_service.confirm_pickup(db, business, reservation.public_code)


@router.patch("/{reservation_id}/status", response_model=ReservationOut)
def update_status(
    reservation_id: int,
    payload: ReservationStatusUpdate,
    business: Business = Depends(get_current_business),
    db: Session = Depends(get_db),
):
    return reservation_service.update_status(db, business, reservation_id, payload.status)
