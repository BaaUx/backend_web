from datetime import datetime, timedelta, timezone

from conftest import auth, make_offer


def test_register_login_and_tenant_isolation(client, register):
    first = register("owner@baaux.mx", "Frutería Uno")
    offer = make_offer(client, first["access_token"])

    second = register("other@baaux.mx", "Frutería Dos")
    listing = client.get("/api/offers", headers=auth(second["access_token"]))
    assert listing.status_code == 200
    assert listing.json()["total"] == 0

    stolen = client.get(f"/api/offers/{offer['id']}", headers=auth(second["access_token"]))
    assert stolen.status_code == 404

    bad_login = client.post(
        "/api/auth/login", json={"email": "owner@baaux.mx", "password": "wrongpass1"}
    )
    assert bad_login.status_code == 401

    good_login = client.post(
        "/api/auth/login", json={"email": "owner@baaux.mx", "password": "demo1234"}
    )
    assert good_login.status_code == 200
    assert good_login.json()["business"]["slug"] == "fruteria-uno"


def test_public_reservation_flow_updates_stock_and_metrics(client, register):
    account = register()
    token = account["access_token"]
    offer = make_offer(client, token, stock=3)

    customer = client.post(
        "/api/customer/auth/register",
        json={"email": "cliente@baaux.mx", "password": "demo1234", "full_name": "Cliente Prueba", "phone": "9991234567"},
    )
    assert customer.status_code == 201
    customer_token = customer.json()["access_token"]
    customer_headers = auth(customer_token)

    pickup = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    created = client.post(
        f"/api/public/offers/{offer['public_id']}/reservations",
        json={
            "customer_name": "Cliente Prueba",
            "customer_phone": "9991234567",
            "quantity": 2,
            "pickup_at": pickup,
        },
        headers=customer_headers,
    )
    assert created.status_code == 201, created.text
    reservation = created.json()
    assert reservation["status"] == "confirmed"

    detail = client.get(f"/api/public/offers/{offer['public_id']}")
    assert detail.status_code == 200
    assert detail.json()["available_units"] == 1

    other = client.post(
        "/api/customer/auth/register",
        json={"email": "cliente4@baaux.mx", "password": "demo1234", "full_name": "Otro Cliente", "phone": "9997654321"},
    )
    assert other.status_code == 201
    too_many = client.post(
        f"/api/public/offers/{offer['public_id']}/reservations",
        json={
            "customer_name": "Otro Cliente",
            "customer_phone": "9997654321",
            "quantity": 2,
            "pickup_at": pickup,
        },
        headers=auth(other.json()["access_token"]),
    )
    assert too_many.status_code == 409
    assert too_many.json()["code"] == "insufficient_stock"

    picked = client.patch(
        f"/api/reservations/{reservation['id']}/status",
        json={"status": "picked_up"},
        headers=auth(token),
    )
    assert picked.status_code == 200
    assert picked.json()["status"] == "picked_up"

    lookup = client.get(f"/api/public/reservations/{reservation['public_code']}")
    assert lookup.status_code == 200
    assert lookup.json()["status"] == "picked_up"

    dashboard = client.get("/api/dashboard", headers=auth(token))
    assert dashboard.status_code == 200
    stats = dashboard.json()
    assert stats["revenue_cents"] == 9000
    assert stats["units_sold"] == 2
    assert stats["offers_active"] == 1

    public_detail = client.get(f"/api/public/offers/{offer['public_id']}")
    assert public_detail.json()["available_units"] == 1


def test_cannot_reduce_stock_below_reserved_units(client, register):
    account = register()
    token = account["access_token"]
    offer = make_offer(client, token, stock=5)
    pickup = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()

    customer = client.post(
        "/api/customer/auth/register",
        json={"email": "cliente2@baaux.mx", "password": "demo1234", "full_name": "Cliente Prueba", "phone": "9991112222"},
    )
    assert customer.status_code == 201
    customer_headers = auth(customer.json()["access_token"])

    response = client.post(
        f"/api/public/offers/{offer['public_id']}/reservations",
        json={
            "customer_name": "Cliente Prueba",
            "customer_phone": "9991112222",
            "quantity": 3,
            "pickup_at": pickup,
        },
        headers=customer_headers,
    )
    assert response.status_code == 201

    update = client.patch(
        f"/api/offers/{offer['id']}", json={"stock": 2}, headers=auth(token)
    )
    assert update.status_code == 409
    assert update.json()["code"] == "stock_below_reserved"


def test_expired_and_paused_offers_are_not_reservable(client, register):
    from app.db.session import SessionLocal
    from app.models import Offer

    account = register()
    token = account["access_token"]
    offer = make_offer(client, token, stock=4)

    customer = client.post(
        "/api/customer/auth/register",
        json={"email": "cliente3@baaux.mx", "password": "demo1234", "full_name": "Cliente Prueba", "phone": "9993334444"},
    )
    assert customer.status_code == 201
    customer_headers = auth(customer.json()["access_token"])

    db = SessionLocal()
    try:
        stored = db.get(Offer, offer["id"])
        stored.expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
        db.commit()
    finally:
        db.close()

    public = client.get(f"/api/public/offers/{offer['public_id']}")
    assert public.status_code == 200
    assert public.json()["status"] == "expired"

    blocked = client.post(
        f"/api/public/offers/{offer['public_id']}/reservations",
        json={
            "customer_name": "Cliente Prueba",
            "customer_phone": "9993334444",
            "quantity": 1,
            "pickup_at": (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat(),
        },
        headers=customer_headers,
    )
    assert blocked.status_code == 409

    paused = make_offer(client, token, title="Oferta pausada")
    paused_response = client.patch(
        f"/api/offers/{paused['id']}/status",
        json={"status": "paused"},
        headers=auth(token),
    )
    assert paused_response.status_code == 200
    hidden = client.get(f"/api/public/offers/{paused['public_id']}")
    assert hidden.status_code == 404

    explore = client.get("/api/public/offers")
    assert all(item["public_id"] != paused["public_id"] for item in explore.json()["items"])

