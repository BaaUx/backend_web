from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_customer, get_db
from app.repositories import reservations as reservation_repo
from app.schemas.reservation import ReservationOut
from app.services import reservations as reservation_service

router = APIRouter(prefix="/customer", tags=["Cliente"])


@router.get("/reservations", response_model=dict)
def my_reservations(
    customer=Depends(get_current_customer),
    db: Session = Depends(get_db),
    page: int = 1,
    page_size: int = 20,
):
    rows, total = reservation_repo.paginate_by_customer(db, customer.id, page=page, page_size=page_size)
    pages = max(1, (total + page_size - 1) // page_size)
    return {
        "items": [reservation_service.to_out(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
    }