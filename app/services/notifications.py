import json
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.models import Notification, Reservation, Offer, Business


def _create(db: Session, *, recipient_role: str, type: str, title: str, body: str, data: dict | None = None,
            customer_id: int | None = None, business_id: int | None = None, dedupe_key: str | None = None) -> Notification | None:
    if dedupe_key:
        existing = db.scalar(select(Notification.id).where(Notification.dedupe_key == dedupe_key))
        if existing:
            return None
    n = Notification(
        recipient_role=recipient_role,
        customer_id=customer_id,
        business_id=business_id,
        type=type,
        title=title,
        body=body,
        data=json.dumps(data, ensure_ascii=False) if data else None,
        dedupe_key=dedupe_key,
    )
    try:
        # Isolated savepoint: a duplicate key collision must not roll back the caller's
        # pending changes (e.g. the reservation being confirmed in the same session).
        with db.begin_nested():
            db.add(n)
            db.flush()
    except IntegrityError:
        if dedupe_key:
            existing = db.scalar(select(Notification.id).where(Notification.dedupe_key == dedupe_key))
            if existing:
                return None
        raise
    return n


def notify_customer(db: Session, customer_id: int, type: str, title: str, body: str, data: dict | None = None, dedupe_key: str | None = None):
    if not customer_id:
        return None
    return _create(db, recipient_role='customer', customer_id=customer_id, type=type, title=title, body=body, data=data, dedupe_key=dedupe_key)


def notify_business(db: Session, business_id: int, type: str, title: str, body: str, data: dict | None = None, dedupe_key: str | None = None):
    if not business_id:
        return None
    return _create(db, recipient_role='business', business_id=business_id, type=type, title=title, body=body, data=data, dedupe_key=dedupe_key)


def list_for_customer(db: Session, customer_id: int, limit: int = 50) -> list[Notification]:
    return list(db.scalars(
        select(Notification).where(Notification.recipient_role == 'customer', Notification.customer_id == customer_id)
        .order_by(Notification.created_at.desc()).limit(limit)
    ).all())


def list_for_business(db: Session, business_id: int, limit: int = 50) -> list[Notification]:
    return list(db.scalars(
        select(Notification).where(Notification.recipient_role == 'business', Notification.business_id == business_id)
        .order_by(Notification.created_at.desc()).limit(limit)
    ).all())


def mark_read(db: Session, notification_id: int, *, customer_id: int | None = None, business_id: int | None = None) -> bool:
    n = db.get(Notification, notification_id)
    if not n:
        return False
    if customer_id is not None and not (n.recipient_role == 'customer' and n.customer_id == customer_id):
        return False
    if business_id is not None and not (n.recipient_role == 'business' and n.business_id == business_id):
        return False
    if not n.read_at:
        n.read_at = utcnow()
        db.commit()
    return True


def mark_all_read(db: Session, *, customer_id: int | None = None, business_id: int | None = None) -> int:
    stmt = select(Notification).where(Notification.read_at.is_(None))
    if customer_id is not None:
        stmt = stmt.where(Notification.recipient_role == 'customer', Notification.customer_id == customer_id)
    if business_id is not None:
        stmt = stmt.where(Notification.recipient_role == 'business', Notification.business_id == business_id)
    rows = list(db.scalars(stmt).all())
    now = utcnow()
    for n in rows:
        n.read_at = now
    if rows:
        db.commit()
    return len(rows)


def reservation_data(r: Reservation) -> dict:
    offer = r.offer
    return {
        'reservation_code': r.public_code,
        'offer_id': r.offer_id,
        'offer_title': getattr(offer, 'title', None),
        'quantity': r.quantity,
        'status': r.status,
        'expires_at': r.expires_at.isoformat() if r.expires_at else None,
    }


def notify_reservation_confirmed(db: Session, r: Reservation):
    data = reservation_data(r)
    notify_customer(db, r.customer_id, 'reservation_confirmed', 'Apartado confirmado',
                    f'Tu apartado {r.public_code} fue confirmado. Recógelo antes de que venza el plazo.', data,
                    dedupe_key=f'customer:{r.customer_id}:reservation_confirmed:{r.public_code}')
    biz_id = r.offer.business_id if r.offer else None
    if biz_id:
        notify_business(db, biz_id, 'reservation_new', 'Nuevo apartado',
                        f'Nuevo apartado {r.public_code} por {r.quantity} unidad(es).', data,
                        dedupe_key=f'business:{biz_id}:reservation_new:{r.public_code}')


def notify_reservation_expired(db: Session, r: Reservation):
    data = reservation_data(r)
    notify_customer(db, r.customer_id, 'reservation_expired', 'Apartado vencido',
                    f'Tu apartado {r.public_code} venció. Las unidades quedaron disponibles nuevamente.', data,
                    dedupe_key=f'customer:{r.customer_id}:reservation_expired:{r.public_code}')
    biz_id = r.offer.business_id if r.offer else None
    if biz_id:
        notify_business(db, biz_id, 'reservation_expired', 'Apartado vencido',
                        f'El apartado {r.public_code} venció sin recogida.', data,
                        dedupe_key=f'business:{biz_id}:reservation_expired:{r.public_code}')
    if r.points_redeemed and r.customer_id:
        notify_customer(db, r.customer_id, 'points_refunded', 'Puntos devueltos',
                        f'Se devolvieron {r.points_redeemed} puntos por el apartado {r.public_code}.', data,
                        dedupe_key=f'customer:{r.customer_id}:points_refunded:{r.public_code}:expired')


def notify_reservation_cancelled(db: Session, r: Reservation, by: str):
    data = reservation_data(r)
    title = 'Apartado cancelado'
    if r.customer_id:
        if by == 'business':
            body = f'Tu apartado {r.public_code} se canceló porque el producto se agotó en tienda.'
        else:
            body = f'Tu apartado {r.public_code} fue cancelado.'
        notify_customer(db, r.customer_id, 'reservation_cancelled', title, body, data,
                        dedupe_key=f'customer:{r.customer_id}:reservation_cancelled:{r.public_code}')
    biz_id = r.offer.business_id if r.offer else None
    if biz_id and by == 'customer':
        notify_business(db, biz_id, 'reservation_cancelled', 'Apartado cancelado',
                        f'El cliente canceló el apartado {r.public_code}.', data,
                        dedupe_key=f'business:{biz_id}:reservation_cancelled:{r.public_code}')
    if r.points_redeemed and r.customer_id:
        notify_customer(db, r.customer_id, 'points_refunded', 'Puntos devueltos',
                        f'Se devolvieron {r.points_redeemed} puntos por el apartado {r.public_code}.', data,
                        dedupe_key=f'customer:{r.customer_id}:points_refunded:{r.public_code}:cancelled')


def notify_reservation_picked_up(db: Session, r: Reservation, points_awarded: int = 0):
    data = reservation_data(r)
    notify_customer(db, r.customer_id, 'reservation_picked_up', 'Producto recogido',
                    f'Tu apartado {r.public_code} fue marcado como recogido.', data,
                    dedupe_key=f'customer:{r.customer_id}:reservation_picked_up:{r.public_code}')
    biz_id = r.offer.business_id if r.offer else None
    if biz_id:
        notify_business(db, biz_id, 'reservation_picked_up', 'Producto recogido',
                        f'Se confirmó la recogida del apartado {r.public_code}.', data,
                        dedupe_key=f'business:{biz_id}:reservation_picked_up:{r.public_code}')
    if points_awarded > 0 and r.customer_id:
        notify_customer(db, r.customer_id, 'points_earned', 'Puntos obtenidos',
                        f'Ganaste {points_awarded} puntos por tu recogida {r.public_code}.', data,
                        dedupe_key=f'customer:{r.customer_id}:points_earned:{r.public_code}')


def notify_near_expiry(db: Session, r: Reservation):
    if not r.customer_id or not r.expires_at:
        return
    mins = int((r.expires_at - utcnow()).total_seconds() / 60)
    if mins < 0 or mins > 15:
        return
    data = reservation_data(r)
    notify_customer(db, r.customer_id, 'reservation_near_expiry', 'Tu apartado está por vencer',
                    f'Tu apartado {r.public_code} vence pronto. Recógelo antes de que termine el plazo.', data,
                    dedupe_key=f'customer:{r.customer_id}:near_expiry:{r.public_code}')


def unread_count(db: Session, *, customer_id: int | None = None, business_id: int | None = None) -> int:
    stmt = select(Notification).where(Notification.read_at.is_(None))
    if customer_id is not None:
        stmt = stmt.where(Notification.recipient_role == 'customer', Notification.customer_id == customer_id)
    if business_id is not None:
        stmt = stmt.where(Notification.recipient_role == 'business', Notification.business_id == business_id)
    from sqlalchemy import func
    return int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
