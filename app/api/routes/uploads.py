import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, UploadFile, status

from app.api.deps import get_current_business
from app.core.config import settings
from app.core.errors import AppError
from app.models import Business

router = APIRouter(prefix="/uploads", tags=["Archivos"])

ALLOWED_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


@router.post("/image", status_code=status.HTTP_201_CREATED)
async def upload_image(
    file: UploadFile, business: Business = Depends(get_current_business)
) -> dict[str, str]:
    if business.is_demo:
        raise AppError("El modo demostración es de solo lectura. Contrata baaUx para operar.", 403, "demo_read_only")
    if file.content_type not in ALLOWED_TYPES:
        raise AppError("Usa una imagen JPG, PNG o WebP.", 422, "invalid_file_type")

    data = await file.read(16)
    signatures = {
        "image/jpeg": lambda b: b[:3] == b"\xff\xd8\xff",
        "image/png": lambda b: b[:8] == b"\x89PNG\r\n\x1a\n",
        "image/webp": lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP",
    }
    if not signatures[file.content_type](data):
        raise AppError("El archivo no es una imagen válida.", 422, "invalid_file_content")
    await file.seek(0)

    settings.upload_path.mkdir(parents=True, exist_ok=True)
    max_bytes = settings.max_upload_mb * 1024 * 1024
    filename = f"{uuid.uuid4().hex}{ALLOWED_TYPES[file.content_type]}"
    destination = settings.upload_path / filename

    size = 0
    try:
        with destination.open("wb") as buffer:
            while chunk := await file.read(1024 * 256):
                size += len(chunk)
                if size > max_bytes:
                    raise AppError(
                        f"La imagen supera el límite de {settings.max_upload_mb} MB.",
                        413,
                        "file_too_large",
                    )
                buffer.write(chunk)
    except AppError:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await file.close()

    if size == 0:
        destination.unlink(missing_ok=True)
        raise AppError("La imagen está vacía.", 422, "empty_file")

    return {"url": f"/uploads/{filename}"}
