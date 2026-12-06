import base64
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from app.core.config import settings
from app.core.errors import AppError
from app.schemas.offer import OfferAiDraftResponse

logger = logging.getLogger("baaux.ai_offers")

try:
    LOCAL_TZ = ZoneInfo("America/Merida")
except ZoneInfoNotFoundError:
    LOCAL_TZ = timezone(timedelta(hours=-6))

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
_TIME_PATTERN = re.compile(r"([01]\d|2[0-3]):[0-5]\d")

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {
            "type": "string",
            "description": "Título atractivo en español, de 3 a 140 caracteres.",
        },
        "description": {
            "type": "string",
            "description": "Descripción breve y persuasiva en español, máximo 600 caracteres.",
        },
        "original_price_cents": {
            "type": "integer",
            "description": "Precio anterior en centavos de MXN (entero positivo).",
        },
        "price_cents": {
            "type": "integer",
            "description": "Precio de oferta en centavos de MXN (entero positivo, menor o igual al original).",
        },
        "stock": {
            "type": "integer",
            "description": "Unidades disponibles como entero positivo.",
        },
        "expires_time_local": {
            "type": "string",
            "description": "Hora límite de hoy en America/Merida con formato HH:MM (24 horas).",
        },
    },
    "required": ["title"],
}

SYSTEM_INSTRUCTION = (
    "Eres un asistente que ayuda a comerciantes locales de Mérida, Yucatán (México) "
    "a crear ofertas flash. Responde SIEMPRE en español (es-MX) y SOLO con un objeto JSON "
    "que cumpla el esquema solicitado. La moneda es MXN y todos los precios deben ir en "
    "centavos enteros. Si no puedes inferir un dato, usa null; no inventes información. "
    "Asegura que original_price_cents sea mayor o igual que price_cents. "
    "expires_time_local debe ser una hora de HOY en formato HH:MM (24 horas) o null."
)


def _build_payload(prompt: str, image_bytes: bytes | None, image_mime: str | None) -> dict:
    parts: list[dict] = []
    now_local = datetime.now(LOCAL_TZ).strftime("%Y-%m-%d")
    text = prompt or "Describe el producto de la foto como una oferta flash."
    parts.append({"text": f"Fecha local actual (America/Merida): {now_local}.\n{text}"})
    if image_bytes:
        parts.append(
            {
                "inline_data": {
                    "mime_type": image_mime or "image/jpeg",
                    "data": base64.b64encode(image_bytes).decode("ascii"),
                }
            }
        )
    return {
        "systemInstruction": {"parts": [{"text": SYSTEM_INSTRUCTION}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
            "temperature": 0.4,
        },
    }


def _extract_draft(data: dict) -> dict:
    try:
        text = data["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError) as exc:
        raise AppError(
            "La IA no devolvió un borrador válido. Intenta de nuevo.",
            502,
            "ai_invalid_response",
        ) from exc
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise AppError(
            "La IA no devolvió un borrador válido. Intenta de nuevo.",
            502,
            "ai_invalid_response",
        ) from exc
    if not isinstance(parsed, dict):
        raise AppError(
            "La IA no devolvió un borrador válido. Intenta de nuevo.",
            502,
            "ai_invalid_response",
        )
    return parsed


def _positive_int(value) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _to_draft(raw: dict) -> OfferAiDraftResponse:
    title = str(raw.get("title") or "").strip()[:140]
    if not title:
        title = "Oferta especial"

    description = raw.get("description")
    if isinstance(description, str):
        description = description.strip()[:1500] or None
    else:
        description = None

    price_cents = _positive_int(raw.get("price_cents"))
    original_price_cents = _positive_int(raw.get("original_price_cents"))
    if price_cents is not None and original_price_cents is not None:
        if original_price_cents < price_cents:
            original_price_cents = price_cents

    expires_time_local = raw.get("expires_time_local")
    if isinstance(expires_time_local, str) and _TIME_PATTERN.fullmatch(expires_time_local.strip()):
        expires_time_local = expires_time_local.strip()
    else:
        expires_time_local = None

    return OfferAiDraftResponse(
        title=title,
        description=description,
        original_price_cents=original_price_cents,
        price_cents=price_cents,
        stock=_positive_int(raw.get("stock")),
        expires_time_local=expires_time_local,
    )


async def generate_offer_draft(
    prompt: str | None, image_bytes: bytes | None, image_mime: str | None
) -> OfferAiDraftResponse:
    prompt = (prompt or "").strip()
    if not prompt and not image_bytes:
        raise AppError(
            "Escribe una frase o sube una foto para generar el borrador.",
            400,
            "ai_input_required",
        )

    api_key = settings.gemini_api_key.strip()
    if not api_key:
        raise AppError(
            "La generación con IA no está configurada. Pide al administrador que defina GEMINI_API_KEY.",
            503,
            "ai_not_configured",
        )

    model = (settings.gemini_model or "gemini-2.5-flash").strip()
    url = f"{GEMINI_BASE_URL}/{model}:generateContent"
    payload = _build_payload(prompt, image_bytes, image_mime)

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(url, params={"key": api_key}, json=payload)
    except httpx.TimeoutException as exc:
        raise AppError(
            "La IA tardó demasiado en responder. Intenta de nuevo.",
            503,
            "ai_timeout",
        ) from exc
    except httpx.HTTPError as exc:
        raise AppError(
            "No pudimos conectar con el servicio de IA. Intenta de nuevo.",
            502,
            "ai_unavailable",
        ) from exc

    if response.status_code == 429:
        raise AppError(
            "El servicio de IA está saturado. Intenta de nuevo en un momento.",
            503,
            "ai_rate_limited",
        )
    if response.status_code >= 500:
        raise AppError(
            "El servicio de IA no está disponible. Intenta más tarde.",
            503,
            "ai_unavailable",
        )
    if response.status_code >= 400:
        logger.warning("Gemini generateContent returned status %s", response.status_code)
        raise AppError(
            "No pudimos generar el borrador. Intenta de nuevo.",
            502,
            "ai_provider_error",
        )

    try:
        data = response.json()
    except ValueError as exc:
        raise AppError(
            "La IA no devolvió un borrador válido. Intenta de nuevo.",
            502,
            "ai_invalid_response",
        ) from exc

    return _to_draft(_extract_draft(data))
