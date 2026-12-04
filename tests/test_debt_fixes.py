from conftest import auth, make_offer, same_day_expiry
from app.db.session import SessionLocal
from app.models import Business, Notification, User


def _register_customer(client, email, phone="9991112233", address="Calle 1", city="Mérida"):
    r = client.post(
        "/api/customer/auth/register",
        json={
            "email": email,
            "password": "demo1234",
            "full_name": "Cliente Prueba",
            "phone": phone,
            "address": address,
            "city": city,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def _redeemable_offer(client, token, price=1000, stock=5):
    payload = {
        "title": "Oferta canje",
        "description": "d",
        "category": "Frutas",
        "price_cents": price,
        "original_price_cents": price * 2,
        "stock": stock,
        "max_per_customer": 0,
        "payment_mode": "in_store",
        "points_enabled": True,
        "points_award": 50,
        "redeem_enabled": True,
        "redeem_points_cost": 20,
        "redeem_benefit": "Descuento",
        "expires_at": same_day_expiry(),
    }
    r = client.post("/api/offers", json=payload, headers=auth(token))
    assert r.status_code == 201, r.text
    return r.json()


def test_redeem_applies_real_discount_and_nets_revenue(client, register):
    acct = register()
    token = acct["access_token"]
    client.patch(
        "/api/business/loyalty",
        json={"loyalty_enabled": True, "points_per_purchase": 50, "points_per_currency": 0},
        headers=auth(token),
    )
    offer = _redeemable_offer(client, token, price=1000, stock=5)
    cust = _register_customer(client, "canje@baau.mx", phone="9991110001")

    first = client.post(
        f"/api/public/offers/{offer['public_id']}/reservations",
        json={"customer_name": "Cliente Prueba", "customer_phone": "9991110001", "quantity": 1},
        headers=auth(cust["access_token"]),
    )
    assert first.status_code == 201, first.text
    client.post(
        f"/api/reservations/confirm-pickup/{first.json()['public_code']}",
        headers=auth(token),
    )

    redeemed = client.post(
        f"/api/public/offers/{offer['public_id']}/reservations",
        json={
            "customer_name": "Cliente Prueba",
            "customer_phone": "9991110001",
            "quantity": 2,
            "redeem_points": True,
        },
        headers=auth(cust["access_token"]),
    )
    assert redeemed.status_code == 201, redeemed.text
    body = redeemed.json()
    assert body["points_redeemed"] == 20
    assert body["subtotal_cents"] == 2000
    assert body["redeem_discount_cents"] == 1000
    assert body["amount_due_cents"] == 1000

    client.post(
        f"/api/reservations/confirm-pickup/{body['public_code']}",
        headers=auth(token),
    )
    dashboard = client.get("/api/dashboard", headers=auth(token)).json()
    assert dashboard["units_sold"] == 3
    assert dashboard["revenue_cents"] == 2000


def test_duplicate_notification_keeps_pending_changes(client, register, monkeypatch):
    acct = register()
    business_id = client.get("/api/business", headers=auth(acct["access_token"])).json()["id"]

    from app.services import notifications

    db = SessionLocal()
    try:
        notifications.notify_business(db, business_id, "prueba", "T", "B", dedupe_key="dup-key")
        db.commit()
    finally:
        db.close()

    from sqlalchemy.orm import Session

    real_scalar = Session.scalar
    state = {"skip": True}

    def fake_scalar(self, stmt, *args, **kwargs):
        if state["skip"]:
            state["skip"] = False
            return None
        return real_scalar(self, stmt, *args, **kwargs)

    monkeypatch.setattr(Session, "scalar", fake_scalar)

    db = SessionLocal()
    try:
        business = db.get(Business, business_id)
        business.name = "Nombre pendiente"
        assert notifications.notify_business(
            db, business_id, "prueba", "T", "B", dedupe_key="dup-key"
        ) is None
        db.commit()
        db.refresh(business)
        assert business.name == "Nombre pendiente"
        count = db.query(Notification).filter(Notification.dedupe_key == "dup-key").count()
        assert count == 1
    finally:
        db.close()


def test_demo_business_cannot_upload(client, register):
    acct = register()
    business_id = client.get("/api/business", headers=auth(acct["access_token"])).json()["id"]
    db = SessionLocal()
    try:
        business = db.get(Business, business_id)
        business.is_demo = True
        db.commit()
    finally:
        db.close()

    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    r = client.post(
        "/api/uploads/image",
        files={"file": ("demo.png", png, "image/png")},
        headers=auth(acct["access_token"]),
    )
    assert r.status_code == 403
    assert r.json()["code"] in {"demo_read_only", "forbidden"}


def test_rate_limit_covers_parameterized_routes_and_cleans_up():
    from app.core import ratelimit

    assert ratelimit._resolve_limit("/api/auth/login") == (10, 60)
    assert ratelimit._resolve_limit("/api/public/offers/ABC123/reservations") == (30, 60)
    assert ratelimit._resolve_limit("/api/public/offers/ABC123") == (120, 60)

    ratelimit._hits.clear()
    ratelimit._hits["stale"] = [1.0]
    ratelimit._cleanup(999_999.0)
    assert "stale" not in ratelimit._hits


def test_business_and_customer_out_include_config_fields(client, register):
    acct = register()
    business = client.get("/api/business", headers=auth(acct["access_token"])).json()
    assert "loyalty_enabled" in business
    assert "points_per_currency" in business
    assert "points_per_purchase" in business

    customer = _register_customer(client, "campos@baau.mx", phone="9991110099", address="Calle 9", city="Progreso")
    data = customer["customer"]
    assert data["address"] == "Calle 9"
    assert data["city"] == "Progreso"

    login = client.post(
        "/api/customer/auth/login",
        json={"email": "campos@baau.mx", "password": "demo1234"},
    )
    assert login.status_code == 200
    assert login.json()["customer"]["address"] == "Calle 9"
    assert login.json()["customer"]["city"] == "Progreso"
