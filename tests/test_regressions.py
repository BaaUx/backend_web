from datetime import datetime, timedelta, timezone

from conftest import auth, make_offer
from app.db.session import SessionLocal
from app.models import Business


def mark_admin(client, token: str) -> None:
    me = client.get("/api/auth/me", headers=auth(token)).json()
    db = SessionLocal()
    try:
        business = db.get(Business, me["business"]["id"])
        business.is_admin = True
        db.commit()
    finally:
        db.close()


def test_closed_offer_cannot_be_reopened(client, register):
    account = register()
    token = account["access_token"]
    offer = make_offer(client, token)
    headers = auth(token)

    r = client.patch(f"/api/offers/{offer['id']}/status", json={"status": "closed"}, headers=headers)
    assert r.status_code == 200
    r = client.patch(f"/api/offers/{offer['id']}/status", json={"status": "active"}, headers=headers)
    assert r.status_code == 409
    assert r.json()["code"] == "invalid_offer_transition"


def test_admin_delivery_correction_reverses_points_once(client, register):
    owner = register()
    token = owner["access_token"]
    mark_admin(client, token)
    offer = make_offer(client, token, stock=5)
    customer = client.post(
        "/api/customer/auth/register",
        json={"email": "corregir@baaux.mx", "password": "demo1234", "full_name": "Corregir Cliente", "phone": "9992221111"},
    )
    customer_token = customer.json()["access_token"]
    pickup = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    reservation = client.post(
        f"/api/public/offers/{offer['public_id']}/reservations",
        json={"customer_name": "Corregir Cliente", "customer_phone": "9992221111", "quantity": 1, "pickup_at": pickup},
        headers=auth(customer_token),
    ).json()

    r = client.post(f"/api/reservations/{reservation['id']}/redeem", headers=auth(token))
    assert r.status_code == 200
    points = client.get("/api/customer/points", headers=auth(customer_token)).json()
    assert points[0]["points"] > 0

    r = client.post(f"/api/reservations/{reservation['id']}/correct-delivery", headers=auth(token))
    assert r.status_code == 200
    assert r.json()["status"] == "confirmed"
    points = client.get("/api/customer/points", headers=auth(customer_token)).json()
    assert points[0]["points"] == 0

    r = client.post(f"/api/reservations/{reservation['id']}/correct-delivery", headers=auth(token))
    assert r.status_code == 409

    audit = client.get("/api/admin/audit", headers=auth(token)).json()
    assert any(a["action"] == "corregir_entrega" for a in audit)
