from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_business
from app.core.config import settings
from app.core.errors import AppError
from app.db.session import get_db
from app.models import Business
from app.schemas.common import Page
from app.schemas.offer import OfferAiDraftResponse, OfferCreate, OfferOut, OfferStatusUpdate, OfferUpdate
from app.services import ai_offers as ai_service
from app.services import offers as offer_service

router = APIRouter(prefix="/offers", tags=["Ofertas"])

AI_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
AI_IMAGE_SIGNATURES = {
    "image/jpeg": lambda b: b[:3] == b"\xff\xd8\xff",
    "image/png": lambda b: b[:8] == b"\x89PNG\r\n\x1a\n",
    "image/webp": lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP",
}


@router.get("", response_model=Page[OfferOut])
def list_offers(
    status_filter: str | None = Query(default=None, alias="status"),
    q: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    business: Business = Depends(get_current_business),
    db: Session = Depends(get_db),
):
    return offer_service.list_offers(
        db, business.id, status=status_filter, q=q, page=page, page_size=page_size
    )


@router.post("", response_model=OfferOut, status_code=status.HTTP_201_CREATED)
def create_offer(
    payload: OfferCreate,
    business: Business = Depends(get_current_business),
    db: Session = Depends(get_db),
):
    return offer_service.create_offer(db, business, payload)


@router.post("/ai-draft", response_model=OfferAiDraftResponse)
async def ai_draft(
    prompt: str | None = Form(default=None),
    image: UploadFile | None = File(default=None),
    business: Business = Depends(get_current_business),
):
    image_bytes: bytes | None = None
    image_mime: str | None = None
    if image is not None:
        if image.content_type not in AI_IMAGE_TYPES:
            raise AppError("Usa una imagen JPG, PNG o WebP.", 422, "invalid_file_type")
        max_bytes = settings.max_upload_mb * 1024 * 1024
        data = await image.read(max_bytes + 1)
        await image.close()
        if not data:
            raise AppError("La imagen está vacía.", 422, "empty_file")
        if len(data) > max_bytes:
            raise AppError(
                f"La imagen supera el límite de {settings.max_upload_mb} MB.",
                413,
                "file_too_large",
            )
        if not AI_IMAGE_SIGNATURES[image.content_type](data[:16]):
            raise AppError("El archivo no es una imagen válida.", 422, "invalid_file_content")
        image_bytes = data
        image_mime = image.content_type

    return await ai_service.generate_offer_draft(prompt=prompt, image_bytes=image_bytes, image_mime=image_mime)


@router.get("/{offer_id}", response_model=OfferOut)
def get_offer(
    offer_id: int,
    business: Business = Depends(get_current_business),
    db: Session = Depends(get_db),
):
    offer = offer_service.get_owned(db, business.id, offer_id)
    return offer_service.to_out(db, offer)


@router.patch("/{offer_id}", response_model=OfferOut)
def update_offer(
    offer_id: int,
    payload: OfferUpdate,
    business: Business = Depends(get_current_business),
    db: Session = Depends(get_db),
):
    return offer_service.update_offer(db, business, offer_id, payload)


@router.patch("/{offer_id}/status", response_model=OfferOut)
def update_offer_status(
    offer_id: int,
    payload: OfferStatusUpdate,
    business: Business = Depends(get_current_business),
    db: Session = Depends(get_db),
):
    return offer_service.set_status(db, business, offer_id, payload.status)
