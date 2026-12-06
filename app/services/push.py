import json
import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError
from app.models import PushSubscription

logger = logging.getLogger("baaux.push")

VALID_ROLES = ("business", "customer")


def is_configured() -> bool:
    return bool(settings.vapid_public_key and settings.vapid_private_key)


def vapid_config() -> dict:
    return {"public_key": settings.vapid_public_key, "enabled": is_configured()}


def subscribe(
    db: Session,
    *,
    role: str,
    actor_id: int,
    endpoint: str,
    p256dh: str,
    auth: str,
) -> PushSubscription:
    if role not in VALID_ROLES:
        raise AppError("Rol de suscripción no válido.", status_code=400, code="invalid_push_role")
    endpoint = endpoint.strip()
    if not endpoint:
        raise AppError("El endpoint de push es obligatorio.", status_code=400, code="invalid_push_endpoint")

    business_id = actor_id if role == "business" else None
    customer_id = actor_id if role == "customer" else None

    existing = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == endpoint))
    if existing is None:
        existing = PushSubscription(endpoint=endpoint)
        db.add(existing)

    existing.role = role
    existing.business_id = business_id
    existing.customer_id = customer_id
    existing.p256dh = p256dh
    existing.auth = auth
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == endpoint))
        if existing is None:
            raise
        existing.role = role
        existing.business_id = business_id
        existing.customer_id = customer_id
        existing.p256dh = p256dh
        existing.auth = auth
        db.commit()
    db.refresh(existing)
    return existing


def unsubscribe(db: Session, *, role: str, actor_id: int, endpoint: str) -> bool:
    subscription = db.scalar(
        select(PushSubscription).where(PushSubscription.endpoint == endpoint.strip())
    )
    if subscription is None:
        return False
    if subscription.role != role:
        return False
    if role == "business" and subscription.business_id != actor_id:
        return False
    if role == "customer" and subscription.customer_id != actor_id:
        return False
    db.delete(subscription)
    db.commit()
    return True


def _subscriptions(db: Session, *, role: str, actor_id: int) -> list[PushSubscription]:
    if role == "business":
        condition = PushSubscription.business_id == actor_id
    else:
        condition = PushSubscription.customer_id == actor_id
    return list(
        db.scalars(
            select(PushSubscription).where(
                PushSubscription.role == role,
                condition,
            )
        ).all()
    )


def send_to_business(
    db: Session,
    business_id: int | None,
    *,
    title: str,
    body: str,
    data: dict | None = None,
) -> int:
    if not business_id:
        return 0
    return _deliver(db, _subscriptions(db, role="business", actor_id=business_id), title, body, data)


def send_to_customer(
    db: Session,
    customer_id: int | None,
    *,
    title: str,
    body: str,
    data: dict | None = None,
) -> int:
    if not customer_id:
        return 0
    return _deliver(db, _subscriptions(db, role="customer", actor_id=customer_id), title, body, data)


def _deliver(
    db: Session,
    subscriptions: list[PushSubscription],
    title: str,
    body: str,
    data: dict | None,
) -> int:
    """Send a web push to every subscription, never raising to the caller.

    Missing VAPID keys, a missing pywebpush install or expired endpoints are
    logged and skipped so the main reservation transaction is never affected.
    """
    if not subscriptions:
        return 0
    if not is_configured():
        logger.info("Web push skipped: VAPID keys are not configured.")
        return 0
    try:
        from pywebpush import webpush
    except Exception:  # pragma: no cover - depends on optional runtime dependency
        logger.warning("Web push skipped: pywebpush is not installed.")
        return 0

    payload = json.dumps(
        {"title": title, "body": body, "data": data or {}}, ensure_ascii=False
    )
    sent = 0
    removed = False
    for subscription in subscriptions:
        try:
            webpush(
                subscription_info={
                    "endpoint": subscription.endpoint,
                    "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
                },
                data=payload,
                vapid_private_key=settings.vapid_private_key,
                vapid_claims={"sub": settings.vapid_subject},
                timeout=10,
            )
            sent += 1
        except Exception as exc:  # noqa: BLE001 - provider errors must not break the request
            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            if status_code in (404, 410):
                db.delete(subscription)
                removed = True
            logger.warning("Web push delivery failed for %s: %s", subscription.endpoint, exc)

    if removed:
        try:
            db.commit()
        except Exception:  # pragma: no cover - cleanup best effort
            db.rollback()
            logger.exception("No se pudieron limpiar suscripciones push vencidas.")
    return sent
