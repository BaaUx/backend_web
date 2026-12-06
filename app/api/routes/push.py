from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import get_push_actor
from app.db.session import get_db
from app.schemas.push import (
    PushSubscriptionIn,
    PushSubscriptionOut,
    PushUnsubscribeIn,
    VapidPublicKeyOut,
)
from app.services import push as push_service

router = APIRouter(prefix="/push", tags=["Web Push"])


@router.get("/vapid-public-key", response_model=VapidPublicKeyOut)
def vapid_public_key() -> dict:
    return push_service.vapid_config()


@router.post(
    "/subscribe",
    response_model=PushSubscriptionOut,
    status_code=status.HTTP_201_CREATED,
)
def subscribe(
    payload: PushSubscriptionIn,
    actor: tuple[str, int] = Depends(get_push_actor),
    db: Session = Depends(get_db),
):
    role, actor_id = actor
    return push_service.subscribe(
        db,
        role=role,
        actor_id=actor_id,
        endpoint=payload.endpoint,
        p256dh=payload.resolved_p256dh,
        auth=payload.resolved_auth,
    )


@router.delete("/unsubscribe")
def unsubscribe(
    payload: PushUnsubscribeIn,
    actor: tuple[str, int] = Depends(get_push_actor),
    db: Session = Depends(get_db),
):
    role, actor_id = actor
    return {
        "ok": push_service.unsubscribe(
            db, role=role, actor_id=actor_id, endpoint=payload.endpoint
        )
    }
