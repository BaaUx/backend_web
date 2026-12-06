from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from conftest import auth, make_offer

from app.repositories import reservations as reservation_repo
from app.services import reservations as reservation_service

LOCAL_TZ = ZoneInfo("America/Merida")


def _register_customer(client, email="horario@baaux.mx", phone="9991112233"):
    response = client.post(
        "/api/customer/auth/register",
        json={
            "email": email,
            "password": "demo1234",
            "full_name": "Cliente Horario",
            "phone": phone,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _set_hours(client, token, opens_at, closes_at):
    return client.patch(
        "/api/business",
        json={"opens_at": opens_at, "closes_at": closes_at},
        headers=auth(token),
    )


def _expires_local(days=0, hour=23, minute=59):
    target = datetime.now(LOCAL_TZ).date() + timedelta(days=days)
    return datetime.combine(target, time(hour, minute), tzinfo=LOCAL_TZ).isoformat()


def _fixed_now(monkeypatch, hour=9, minute=0):
    today = datetime.now(LOCAL_TZ).date()
    fixed_local = datetime.combine(today, time(hour, minute), tzinfo=LOCAL_TZ)
    fixed_utc = fixed_local.astimezone(timezone.utc)
    monkeypatch.setattr(reservation_service, "utcnow", lambda: fixed_utc)
    monkeypatch.setattr(reservation_repo, "utcnow", lambda: fixed_utc)
    return fixed_local


def _reserve(client, offer, customer_token, quantity=1):
    return client.post(
        f"/api/public/offers/{offer['public_id']}/reservations",
        json={
            "customer_name": "Cliente Horario",
            "customer_phone": "9991112233",
            "quantity": quantity,
        },
        headers=auth(customer_token),
    )


def _as_utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def test_business_hours_round_trip(client, register):
    token = register()["access_token"]

    updated = _set_hours(client, token, "09:00", "18:00")
    assert updated.status_code == 200, updated.text
    assert updated.json()["opens_at"] == "09:00"
    assert updated.json()["closes_at"] == "18:00"

    business = client.get("/api/business", headers=auth(token)).json()
    assert business["opens_at"] == "09:00"
    assert business["closes_at"] == "18:00"

    me = client.get("/api/auth/me", headers=auth(token)).json()
    assert me["business"]["opens_at"] == "09:00"
    assert me["business"]["closes_at"] == "18:00"


def test_business_hours_reject_invalid_input(client, register):
    token = register()["access_token"]

    only_open = client.patch(
        "/api/business", json={"opens_at": "09:00"}, headers=auth(token)
    )
    assert only_open.status_code == 409
    assert only_open.json()["code"] == "invalid_hours"

    inverted = _set_hours(client, token, "18:00", "09:00")
    assert inverted.status_code == 409
    assert inverted.json()["code"] == "invalid_hours"

    equal = _set_hours(client, token, "09:00", "09:00")
    assert equal.status_code == 409
    assert equal.json()["code"] == "invalid_hours"

    bad_format = _set_hours(client, token, "25:00", "26:00")
    assert bad_format.status_code == 422
    assert bad_format.json()["code"] == "validation_error"


def test_public_offer_and_business_expose_hours(client, register):
    account = register()
    token = account["access_token"]
    offer = make_offer(client, token)
    assert _set_hours(client, token, "08:30", "20:00").status_code == 200

    detail = client.get(f"/api/public/offers/{offer['public_id']}")
    assert detail.status_code == 200
    assert detail.json()["business"]["opens_at"] == "08:30"
    assert detail.json()["business"]["closes_at"] == "20:00"

    page = client.get(f"/api/public/businesses/{account['business']['slug']}")
    assert page.status_code == 200
    assert page.json()["business"]["opens_at"] == "08:30"
    assert page.json()["business"]["closes_at"] == "20:00"


def test_reservation_open_now_uses_one_hour_or_closing(client, register, monkeypatch):
    account = register()
    token = account["access_token"]
    offer = make_offer(client, token)
    fixed_local = _fixed_now(monkeypatch, hour=9)
    assert _set_hours(client, token, "08:00", "10:00").status_code == 200
    customer = _register_customer(client)

    response = _reserve(client, offer, customer["access_token"])
    assert response.status_code == 201, response.text
    body = response.json()
    assert _as_utc(body["pickup_at"]) == fixed_local.astimezone(timezone.utc)
    assert _as_utc(body["expires_at"]) == fixed_local.replace(hour=10, minute=0).astimezone(timezone.utc)


def test_reservation_before_opening_scheduled_today(client, register, monkeypatch):
    account = register()
    token = account["access_token"]
    offer = make_offer(client, token)
    fixed_local = _fixed_now(monkeypatch, hour=7)
    assert _set_hours(client, token, "09:00", "18:00").status_code == 200
    customer = _register_customer(client)

    response = _reserve(client, offer, customer["access_token"])
    assert response.status_code == 201, response.text
    body = response.json()
    expected_pickup = fixed_local.replace(hour=9, minute=0)
    expected_expiry = fixed_local.replace(hour=10, minute=0)
    assert _as_utc(body["pickup_at"]) == expected_pickup.astimezone(timezone.utc)
    assert _as_utc(body["expires_at"]) == expected_expiry.astimezone(timezone.utc)


def test_reservation_after_closing_scheduled_next_day(client, register, monkeypatch):
    account = register()
    token = account["access_token"]
    offer = make_offer(client, token, expires_at=_expires_local(days=1))
    fixed_local = _fixed_now(monkeypatch, hour=22)
    assert _set_hours(client, token, "09:00", "18:00").status_code == 200
    customer = _register_customer(client)

    response = _reserve(client, offer, customer["access_token"])
    assert response.status_code == 201, response.text
    body = response.json()
    expected_pickup = (fixed_local + timedelta(days=1)).replace(hour=9, minute=0)
    expected_expiry = (fixed_local + timedelta(days=1)).replace(hour=10, minute=0)
    assert _as_utc(body["pickup_at"]) == expected_pickup.astimezone(timezone.utc)
    assert _as_utc(body["expires_at"]) == expected_expiry.astimezone(timezone.utc)


def test_reservation_near_closing_scheduled_next_day(client, register, monkeypatch):
    account = register()
    token = account["access_token"]
    offer = make_offer(client, token, expires_at=_expires_local(days=1))
    fixed_local = _fixed_now(monkeypatch, hour=17, minute=50)
    assert _set_hours(client, token, "09:00", "18:00").status_code == 200
    customer = _register_customer(client)

    response = _reserve(client, offer, customer["access_token"])
    assert response.status_code == 201, response.text
    body = response.json()
    expected_pickup = (fixed_local + timedelta(days=1)).replace(hour=9, minute=0)
    expected_expiry = (fixed_local + timedelta(days=1)).replace(hour=10, minute=0)
    assert _as_utc(body["pickup_at"]) == expected_pickup.astimezone(timezone.utc)
    assert _as_utc(body["expires_at"]) == expected_expiry.astimezone(timezone.utc)


def test_offer_expiring_before_next_open_rejected(client, register, monkeypatch):
    account = register()
    token = account["access_token"]
    offer = make_offer(client, token)
    _fixed_now(monkeypatch, hour=22)
    assert _set_hours(client, token, "09:00", "18:00").status_code == 200
    customer = _register_customer(client)

    response = _reserve(client, offer, customer["access_token"])
    assert response.status_code == 400, response.text
    assert response.json()["code"] == "offer_expires_before_open"
    assert "vence antes" in response.json()["detail"]


def test_reservation_without_hours_keeps_one_hour_hold(client, register, monkeypatch):
    account = register()
    token = account["access_token"]
    offer = make_offer(client, token)
    fixed_local = _fixed_now(monkeypatch)
    customer = _register_customer(client)

    response = _reserve(client, offer, customer["access_token"])
    assert response.status_code == 201, response.text
    body = response.json()
    assert _as_utc(body["pickup_at"]) == fixed_local.astimezone(timezone.utc)
    expected = fixed_local + timedelta(hours=1)
    assert _as_utc(body["expires_at"]) == expected.astimezone(timezone.utc)
