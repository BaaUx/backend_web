from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_customer, get_db
from app.core.errors import NotFoundError
from app.repositories import customer_favorites as favorite_repo
from app.repositories import offers as offer_repo
from app.repositories import reservations as reservation_repo
from app.schemas.favorite import FavoriteListOut, FavoriteToggleOut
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


@router.post("/reservations/{code}/cancel", response_model=dict)
def cancel_my_reservation(code: str, customer=Depends(get_current_customer), db: Session = Depends(get_db)):
    reservation = reservation_service.cancel_by_customer(db, customer.id, code)
    return reservation.model_dump(mode="json")


@router.get("/favorites", response_model=FavoriteListOut)
def my_favorites(customer=Depends(get_current_customer), db: Session = Depends(get_db)):
    return {"items": favorite_repo.list_offer_public_ids(db, customer.id)}


@router.post("/favorites/{public_id}", response_model=FavoriteToggleOut)
def add_favorite(public_id: str, customer=Depends(get_current_customer), db: Session = Depends(get_db)):
    offer = offer_repo.get_by_public_id(db, public_id)
    if not offer:
        raise NotFoundError("No encontramos esta oferta.")
    existing = favorite_repo.get_by_customer_and_offer(db, customer.id, offer.id)
    if not existing:
        favorite_repo.add(db, customer.id, offer.id)
        db.commit()
    return {"public_id": public_id, "favorited": True}


@router.delete("/favorites/{public_id}", response_model=FavoriteToggleOut)
def remove_favorite(public_id: str, customer=Depends(get_current_customer), db: Session = Depends(get_db)):
    offer = offer_repo.get_by_public_id(db, public_id)
    if not offer:
        raise NotFoundError("No encontramos esta oferta.")
    existing = favorite_repo.get_by_customer_and_offer(db, customer.id, offer.id)
    if existing:
        favorite_repo.remove(db, existing)
        db.commit()
    return {"public_id": public_id, "favorited": False}
