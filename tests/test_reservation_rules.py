from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from conftest import auth, make_offer

from app.db.session import SessionLocal
from app.models import Reservation

LOCAL_TZ = ZoneInfo("America/Merida")


def _register_customer(client, email="reglas@baaux.mx", phone="9991112233"):
    response = client.post(
        "/api/customer/auth/register",
        json={
            "email": email,
            "password": "demo1234",
            "full_name": "Cliente Reglas",
            "phone": phone,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _reserve(client, offer, token, quantity=1, phone="9991112233", name="Cliente Reglas"):
    return client.post(
        f"/api/public/offers/{offer['public_id']}/reservations",
        json={"customer_name": name, "customer_phone": phone, "quantity": quantity},
        headers=auth(token),
    )


def _set_reservation(code, **fields):
    db = SessionLocal()
    try:
        reservation = db.query(Reservation).filter_by(public_code=code).first()
        assert reservation is not None
        for field, value in fields.items():
            setattr(reservation, field, value)
        db.commit()
    finally:
        db.close()


def _expires_local(days=0, hour=23, minute=59):
    target = datetime.now(LOCAL_TZ).date() + timedelta(days=days)
    return datetime.combine(target, time(hour, minute), tzinfo=LOCAL_TZ).isoformat()


def test_reservation_quantity_limit_is_three(client, register):
    account = register()
    offer = make_offer(client, account["access_token"], stock=10)
    customer = _register_customer(client)

    response = _reserve(client, offer, customer["access_token"], quantity=4)
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "quantity_limit"


def test_customer_can_hold_two_active_reservations_and_third_is_rejected(client, register):
    account = register()
    token = account["access_token"]
    offers = [make_offer(client, token, stock=5) for _ in range(3)]
    customer = _register_customer(client)

    first = _reserve(client, offers[0], customer["access_token"])
    assert first.status_code == 201, first.text
    assert first.json()["status"] == "confirmed"
    second = _reserve(client, offers[1], customer["access_token"])
    assert second.status_code == 201, second.text
    assert second.json()["status"] == "confirmed"

    active = client.get("/api/customer/reservations", headers=auth(customer["access_token"]))
    assert active.status_code == 200, active.text
    assert active.json()["total"] == 2

    blocked = _reserve(client, offers[2], customer["access_token"])
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == "active_reservation_limit"


def test_customer_can_hold_two_active_reservations_for_the_same_offer(client, register):
    account = register()
    offer = make_offer(client, account["access_token"], stock=6)
    customer = _register_customer(client, "mismaoferta@baaux.mx", phone="9991110066")

    first = _reserve(client, offer, customer["access_token"], phone="9991110066")
    assert first.status_code == 201, first.text
    second = _reserve(client, offer, customer["access_token"], phone="9991110066")
    assert second.status_code == 201, second.text
    assert second.json()["public_code"] != first.json()["public_code"]

    blocked = _reserve(client, offer, customer["access_token"], phone="9991110066")
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == "active_reservation_limit"


def test_expired_confirmed_reservations_do_not_consume_active_slots(client, register):
    first_business = register()
    second_business = register()
    first_offer = make_offer(client, first_business["access_token"], stock=5)
    second_offer = make_offer(client, second_business["access_token"], stock=5)
    customer = _register_customer(client, "vencidas@baaux.mx", phone="9991110077")

    expired_codes = []
    for _ in range(2):
        response = _reserve(client, first_offer, customer["access_token"], phone="9991110077")
        assert response.status_code == 201, response.text
        expired_codes.append(response.json()["public_code"])

    # Simula reservas confirmadas que ya vencieron pero aún no pasaron por el
    # barrido global de expiración (el barrido por comercio no las toca).
    for code in expired_codes:
        _set_reservation(
            code,
            status="confirmed",
            expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
        )

    allowed = _reserve(client, second_offer, customer["access_token"], phone="9991110077")
    assert allowed.status_code == 201, allowed.text
    assert allowed.json()["status"] == "confirmed"


def test_quantity_limit_allows_exactly_three_units(client, register):
    account = register()
    offer = make_offer(client, account["access_token"], stock=5)
    customer = _register_customer(client, "exacto3@baaux.mx", phone="9991110033")

    response = _reserve(
        client, offer, customer["access_token"], quantity=3, phone="9991110033"
    )
    assert response.status_code == 201, response.text
    assert response.json()["quantity"] == 3


def test_active_limit_releases_slot_after_cancelling_one(client, register):
    account = register()
    token = account["access_token"]
    offers = [make_offer(client, token, stock=5) for _ in range(3)]
    customer = _register_customer(client, "cupo@baaux.mx", phone="9991110044")

    first = _reserve(client, offers[0], customer["access_token"], phone="9991110044")
    assert first.status_code == 201, first.text
    second = _reserve(client, offers[1], customer["access_token"], phone="9991110044")
    assert second.status_code == 201, second.text

    blocked = _reserve(client, offers[2], customer["access_token"], phone="9991110044")
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == "active_reservation_limit"

    cancelled = client.post(
        f"/api/customer/reservations/{first.json()['public_code']}/cancel",
        headers=auth(customer["access_token"]),
    )
    assert cancelled.status_code == 200, cancelled.text

    allowed = _reserve(client, offers[2], customer["access_token"], phone="9991110044")
    assert allowed.status_code == 201, allowed.text


def test_two_no_shows_block_new_reservations_for_24_hours(client, register):
    account = register()
    token = account["access_token"]
    offers = [make_offer(client, token, stock=5) for _ in range(3)]
    customer = _register_customer(client)

    first = _reserve(client, offers[0], customer["access_token"])
    assert first.status_code == 201, first.text
    _set_reservation(
        first.json()["public_code"],
        status="expired",
        expires_at=datetime.now(timezone.utc) - timedelta(hours=2),
    )

    second = _reserve(client, offers[1], customer["access_token"])
    assert second.status_code == 201, second.text
    _set_reservation(
        second.json()["public_code"],
        status="expired",
        expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
    )

    blocked = _reserve(client, offers[2], customer["access_token"])
    assert blocked.status_code == 403, blocked.text
    assert blocked.json()["code"] == "no_show_block"
    assert "Podrás volver a apartar" in blocked.json()["detail"]


def test_on_time_cancellation_releases_stock_and_is_not_a_no_show(client, register):
    account = register()
    token = account["access_token"]
    offers = [make_offer(client, token, stock=5) for _ in range(3)]
    customer = _register_customer(client)

    cancelled = _reserve(client, offers[0], customer["access_token"])
    assert cancelled.status_code == 201, cancelled.text
    cancel_response = client.post(
        f"/api/customer/reservations/{cancelled.json()['public_code']}/cancel",
        headers=auth(customer["access_token"]),
    )
    assert cancel_response.status_code == 200, cancel_response.text

    released = client.get(f"/api/public/offers/{offers[0]['public_id']}")
    assert released.json()["available_units"] == offers[0]["stock"]

    expired = _reserve(client, offers[1], customer["access_token"])
    assert expired.status_code == 201, expired.text
    _set_reservation(
        expired.json()["public_code"],
        status="expired",
        expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
    )

    # One real no-show (plus one on-time cancellation) is still allowed.
    allowed = _reserve(client, offers[2], customer["access_token"])
    assert allowed.status_code == 201, allowed.text


def test_pickup_tolerance_allows_recent_confirmed_expiry(client, register):
    account = register()
    token = account["access_token"]
    offer = make_offer(client, token, stock=2)
    customer = _register_customer(client)
    reservation = _reserve(client, offer, customer["access_token"])
    assert reservation.status_code == 201, reservation.text

    _set_reservation(
        reservation.json()["public_code"],
        status="confirmed",
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=10),
    )

    picked = client.post(
        f"/api/reservations/confirm-pickup/{reservation.json()['public_code']}",
        headers=auth(token),
    )
    assert picked.status_code == 200, picked.text
    assert picked.json()["status"] == "picked_up"


def test_pickup_tolerance_reassigns_recent_expired_unit(client, register):
    account = register()
    token = account["access_token"]
    offer = make_offer(client, token, stock=2)
    customer = _register_customer(client)
    reservation = _reserve(client, offer, customer["access_token"])
    assert reservation.status_code == 201, reservation.text

    _set_reservation(
        reservation.json()["public_code"],
        status="expired",
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=10),
    )

    picked = client.post(
        f"/api/reservations/confirm-pickup/{reservation.json()['public_code']}",
        headers=auth(token),
    )
    assert picked.status_code == 200, picked.text
    assert picked.json()["status"] == "picked_up"


def test_pickup_tolerance_awards_loyalty_points(client, register):
    account = register()
    token = account["access_token"]
    client.patch(
        "/api/business/loyalty",
        json={"loyalty_enabled": True, "points_per_purchase": 10, "points_per_currency": 0},
        headers=auth(token),
    )
    offer = make_offer(client, token, stock=2)
    customer = _register_customer(client, "puntos@baaux.mx", phone="9991110055")
    reservation = _reserve(client, offer, customer["access_token"], phone="9991110055")
    assert reservation.status_code == 201, reservation.text

    _set_reservation(
        reservation.json()["public_code"],
        status="expired",
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=10),
    )

    picked = client.post(
        f"/api/reservations/confirm-pickup/{reservation.json()['public_code']}",
        headers=auth(token),
    )
    assert picked.status_code == 200, picked.text
    assert picked.json()["status"] == "picked_up"
    assert picked.json()["points_awarded"] >= 10

    points = client.get("/api/customer/points", headers=auth(customer["access_token"]))
    assert points.status_code == 200, points.text
    assert sum(item["points"] for item in points.json()) >= 10


def test_pickup_tolerance_rejects_expired_unit_already_reassigned(client, register):
    account = register()
    token = account["access_token"]
    offer = make_offer(client, token, stock=1)
    first_customer = _register_customer(client, email="primero@baaux.mx", phone="9991110001")
    second_customer = _register_customer(client, email="segundo@baaux.mx", phone="9991110002")

    first = _reserve(client, offer, first_customer["access_token"], phone="9991110001")
    assert first.status_code == 201, first.text
    _set_reservation(
        first.json()["public_code"],
        status="expired",
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=10),
    )

    second = _reserve(client, offer, second_customer["access_token"], phone="9991110002")
    assert second.status_code == 201, second.text

    blocked = client.post(
        f"/api/reservations/confirm-pickup/{first.json()['public_code']}",
        headers=auth(token),
    )
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == "reservation_expired"


def test_pickup_after_tolerance_window_is_rejected(client, register):
    account = register()
    token = account["access_token"]
    offer = make_offer(client, token, stock=2)
    customer = _register_customer(client)
    reservation = _reserve(client, offer, customer["access_token"])
    assert reservation.status_code == 201, reservation.text

    _set_reservation(
        reservation.json()["public_code"],
        status="confirmed",
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=20),
    )

    blocked = client.post(
        f"/api/reservations/confirm-pickup/{reservation.json()['public_code']}",
        headers=auth(token),
    )
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == "reservation_expired"


def test_business_cancellation_notifies_customer_and_releases_stock(client, register):
    account = register()
    token = account["access_token"]
    offer = make_offer(client, token, stock=2)
    customer = _register_customer(client)
    reservation = _reserve(client, offer, customer["access_token"])
    assert reservation.status_code == 201, reservation.text

    cancelled = client.patch(
        f"/api/reservations/{reservation.json()['id']}/status",
        json={"status": "cancelled"},
        headers=auth(token),
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"

    notifications = client.get(
        "/api/customer/notifications", headers=auth(customer["access_token"])
    ).json()
    assert any("agotó en tienda" in item["body"] for item in notifications)

    released = client.get(f"/api/public/offers/{offer['public_id']}")
    assert released.json()["available_units"] == offer["stock"]


def test_offers_can_expire_within_seven_days_but_not_later(client, register):
    account = register()
    token = account["access_token"]

    valid = make_offer(client, token, expires_at=_expires_local(days=3))
    assert valid["expires_at"] is not None

    payload = {
        "title": "Oferta lejana",
        "price_cents": 1000,
        "original_price_cents": 2000,
        "stock": 2,
        "expires_at": _expires_local(days=8),
    }
    rejected = client.post("/api/offers", json=payload, headers=auth(token))
    assert rejected.status_code == 422, rejected.text
    assert rejected.json()["code"] == "validation_error"


def test_push_subscribe_and_unsubscribe_for_business_and_customer(client, register):
    account = register()
    merchant_token = account["access_token"]

    key = client.get("/api/push/vapid-public-key")
    assert key.status_code == 200
    assert "public_key" in key.json()

    endpoint = "https://push.example.test/subscription/merchant"
    subscribed = client.post(
        "/api/push/subscribe",
        json={"endpoint": endpoint, "keys": {"p256dh": "clave-publica", "auth": "secreto"}},
        headers=auth(merchant_token),
    )
    assert subscribed.status_code == 201, subscribed.text
    assert subscribed.json()["role"] == "business"

    removed = client.request(
        "DELETE",
        "/api/push/unsubscribe",
        json={"endpoint": endpoint},
        headers=auth(merchant_token),
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["ok"] is True

    customer = _register_customer(client)
    customer_endpoint = "https://push.example.test/subscription/customer"
    subscribed = client.post(
        "/api/push/subscribe",
        json={"endpoint": customer_endpoint, "p256dh": "clave-publica", "auth": "secreto"},
        headers=auth(customer["access_token"]),
    )
    assert subscribed.status_code == 201, subscribed.text
    assert subscribed.json()["role"] == "customer"
