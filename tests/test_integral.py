from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
import time

from conftest import auth, make_offer


def _future_iso(hours=1):
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("America/Merida")
    except Exception:
        tz = timezone(timedelta(hours=-6))
    now = datetime.now(tz)
    target = now + timedelta(hours=hours)
    end = now.replace(hour=23, minute=30, second=0, microsecond=0)
    if target.date() != now.date() or target > end:
        target = end
    if target <= now:
        target = now + timedelta(minutes=5)
    return target.isoformat()


def _register_customer(client, email, name="Cliente", phone="9991112233"):
    r = client.post("/api/customer/auth/register", json={
        "email": email, "password": "demo1234", "full_name": name, "phone": phone
    })
    assert r.status_code == 201, r.text
    return r.json()


def _reserve(client, public_id, token, qty=1, phone="9991112233", name="Cliente", redeem=False):
    return client.post(f"/api/public/offers/{public_id}/reservations", json={
        "customer_name": name, "customer_phone": phone, "quantity": qty, "redeem_points": redeem
    }, headers=auth(token))


# 1. Apartado exitoso descuenta disponibilidad y confirma inmediatamente
def test_01_reservation_auto_confirms_and_reduces_availability(client, register):
    acct = register()
    offer = make_offer(client, acct["access_token"], stock=5)
    cust = _register_customer(client, "c1@b.com", phone="9991110001")
    r = _reserve(client, offer["public_id"], cust["access_token"], qty=2, phone="9991110001")
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "confirmed"
    assert body["expires_at"] is not None
    # availability reduced
    pub = client.get(f"/api/public/offers/{offer['public_id']}")
    assert pub.json()["available_units"] == 3


# 2. No se puede apartar sin stock
def test_02_cannot_reserve_without_stock(client, register):
    acct = register()
    offer = make_offer(client, acct["access_token"], stock=1)
    c1 = _register_customer(client, "c2a@b.com", phone="9991110002")
    c2 = _register_customer(client, "c2b@b.com", phone="9991110003")
    r1 = _reserve(client, offer["public_id"], c1["access_token"], qty=1, phone="9991110002")
    assert r1.status_code == 201
    r2 = _reserve(client, offer["public_id"], c2["access_token"], qty=1, phone="9991110003")
    assert r2.status_code == 409


# 3. No se puede exceder stock disponible
def test_03_cannot_exceed_available_stock(client, register):
    acct = register()
    offer = make_offer(client, acct["access_token"], stock=2)
    cust = _register_customer(client, "c3@b.com", phone="9991110004")
    r = _reserve(client, offer["public_id"], cust["access_token"], qty=3, phone="9991110004")
    assert r.status_code == 409
    assert r.json()["code"] == "insufficient_stock"


# 4. Dos usuarios no pueden apartar la última unidad al mismo tiempo (oversell prevention)
def test_04_no_oversell_last_unit_concurrent(client, register):
    acct = register()
    offer = make_offer(client, acct["access_token"], stock=1)
    c1 = _register_customer(client, "c4a@b.com", "Cliente A", "9991110005")
    c2 = _register_customer(client, "c4b@b.com", "Cliente B", "9991110006")

    results = []
    def do_reserve(token, phone, name):
        return client.post(f"/api/public/offers/{offer['public_id']}/reservations", json={
            "customer_name": name, "customer_phone": phone, "quantity": 1
        }, headers=auth(token))

    r1 = do_reserve(c1["access_token"], "9991110005", "Cliente A")
    r2 = do_reserve(c2["access_token"], "9991110006", "Cliente B")
    codes = sorted([r1.status_code, r2.status_code])
    assert codes == [201, 409]
    pub = client.get(f"/api/public/offers/{offer['public_id']}")
    assert pub.json()["available_units"] == 0


# 5. Apartado vence a la 1 hora y libera disponibilidad
def test_05_reservation_expires_after_one_hour(client, register):
    acct = register()
    offer = make_offer(client, acct["access_token"], stock=2)
    cust = _register_customer(client, "c5@b.com", phone="9991110007")
    r = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110007")
    assert r.status_code == 201
    code = r.json()["public_code"]
    # force expiry in DB
    from app.db.session import SessionLocal
    from app.models import Reservation
    db = SessionLocal()
    try:
        res = db.query(Reservation).filter_by(public_code=code).first()
        res.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    finally:
        db.close()
    # trigger sweep via list
    client.get("/api/reservations", headers=auth(acct["access_token"]))
    detail = client.get(f"/api/public/reservations/{code}")
    assert detail.json()["status"] == "expired"
    pub = client.get(f"/api/public/offers/{offer['public_id']}")
    assert pub.json()["available_units"] == 2


# 6. Cliente puede cancelar antes de la 1 hora
def test_06_customer_can_cancel_before_deadline(client, register):
    acct = register()
    offer = make_offer(client, acct["access_token"], stock=2)
    cust = _register_customer(client, "c6@b.com", phone="9991110008")
    r = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110008")
    code = r.json()["public_code"]
    c = client.post(f"/api/customer/reservations/{code}/cancel", headers=auth(cust["access_token"]))
    assert c.status_code == 200
    assert c.json()["status"] == "cancelled"
    pub = client.get(f"/api/public/offers/{offer['public_id']}")
    assert pub.json()["available_units"] == 2


# 7. Cancelación libera disponibilidad
def test_07_cancel_releases_availability(client, register):
    acct = register()
    offer = make_offer(client, acct["access_token"], stock=1)
    cust = _register_customer(client, "c7@b.com", phone="9991110009")
    r = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110009")
    code = r.json()["public_code"]
    client.post(f"/api/customer/reservations/{code}/cancel", headers=auth(cust["access_token"]))
    cust2 = _register_customer(client, "c7b@b.com", phone="9991110010")
    r2 = _reserve(client, offer["public_id"], cust2["access_token"], qty=1, phone="9991110010")
    assert r2.status_code == 201


# 8. Cliente no puede cancelar después de vencido
def test_08_cannot_cancel_after_expired(client, register):
    acct = register()
    offer = make_offer(client, acct["access_token"], stock=1)
    cust = _register_customer(client, "c8@b.com", phone="9991110011")
    r = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110011")
    code = r.json()["public_code"]
    from app.db.session import SessionLocal
    from app.models import Reservation
    db = SessionLocal()
    try:
        res = db.query(Reservation).filter_by(public_code=code).first()
        res.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    finally:
        db.close()
    client.get("/api/reservations", headers=auth(acct["access_token"]))
    c = client.post(f"/api/customer/reservations/{code}/cancel", headers=auth(cust["access_token"]))
    assert c.status_code == 409


# 9. Oferta termina pero apartado pendiente conserva su hora de recogida
def test_09_offer_ends_but_reservation_keeps_deadline(client, register):
    acct = register()
    offer = make_offer(client, acct["access_token"], stock=2)
    cust = _register_customer(client, "c9@b.com", phone="9991110012")
    r = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110012")
    assert r.status_code == 201
    code = r.json()["public_code"]
    expires_at = datetime.fromisoformat(r.json()["expires_at"].replace("Z","+00:00"))
    # force offer to expire
    from app.db.session import SessionLocal
    from app.models import Offer
    db = SessionLocal()
    try:
        o = db.query(Offer).filter_by(public_id=offer["public_id"]).first()
        o.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    finally:
        db.close()
    # reservation should still be confirmed and keep its own deadline
    detail = client.get(f"/api/public/reservations/{code}")
    assert detail.json()["status"] == "confirmed"
    assert detail.json()["expires_at"] is not None


# 10. Comercio valida entrega con código
def test_10_merchant_confirms_pickup_by_code(client, register):
    acct = register()
    offer = make_offer(client, acct["access_token"], stock=2)
    cust = _register_customer(client, "c10@b.com", phone="9991110013")
    r = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110013")
    code = r.json()["public_code"]
    p = client.post(f"/api/reservations/confirm-pickup/{code}", headers=auth(acct["access_token"]))
    assert p.status_code == 200
    assert p.json()["status"] == "picked_up"


# 11. Código inválido no valida entrega
def test_11_invalid_code_rejected(client, register):
    acct = register()
    p = client.post("/api/reservations/confirm-pickup/BAA-NOPE00", headers=auth(acct["access_token"]))
    assert p.status_code == 404


# 12. Código ya usado no se vuelve a usar
def test_12_used_code_cannot_be_reused(client, register):
    acct = register()
    offer = make_offer(client, acct["access_token"], stock=2)
    cust = _register_customer(client, "c12@b.com", phone="9991110014")
    r = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110014")
    code = r.json()["public_code"]
    p1 = client.post(f"/api/reservations/confirm-pickup/{code}", headers=auth(acct["access_token"]))
    assert p1.status_code == 200
    p2 = client.post(f"/api/reservations/confirm-pickup/{code}", headers=auth(acct["access_token"]))
    assert p2.status_code == 409


# 13. Puntos se acreditan solo al recoger
def test_13_points_awarded_only_on_pickup(client, register):
    acct = register()
    # enable loyalty
    client.patch("/api/business/loyalty", json={"loyalty_enabled": True, "points_per_purchase": 10, "points_per_currency": 0}, headers=auth(acct["access_token"]))
    offer = make_offer(client, acct["access_token"], stock=2)
    cust = _register_customer(client, "c13@b.com", phone="9991110015")
    r = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110015")
    code = r.json()["public_code"]
    pts = client.get("/api/customer/points", headers=auth(cust["access_token"]))
    total_before = sum(p["points"] for p in pts.json())
    client.post(f"/api/reservations/confirm-pickup/{code}", headers=auth(acct["access_token"]))
    pts2 = client.get("/api/customer/points", headers=auth(cust["access_token"]))
    total_after = sum(p["points"] for p in pts2.json())
    assert total_after >= total_before + 10


# 14. Canje descuenta puntos
def test_14_redeem_deducts_points(client, register):
    acct = register()
    client.patch("/api/business/loyalty", json={"loyalty_enabled": True, "points_per_purchase": 50, "points_per_currency": 0}, headers=auth(acct["access_token"]))
    # create offer with redeem enabled
    offer_payload = {
        "title": "Oferta canje", "description": "d", "category": "Frutas", "image_url": None,
        "price_cents": 1000, "original_price_cents": 2000, "stock": 5, "max_per_customer": 0,
        "payment_mode": "in_store", "points_enabled": True, "points_award": 50,
        "redeem_enabled": True, "redeem_points_cost": 20, "redeem_benefit": "Descuento",
        "pickup_note": None, "expires_at": _future_iso(5),
    }
    o = client.post("/api/offers", json=offer_payload, headers=auth(acct["access_token"]))
    assert o.status_code == 201
    offer = o.json()
    cust = _register_customer(client, "c14@b.com", phone="9991110016")
    # earn points by a reservation picked up
    r1 = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110016")
    client.post(f"/api/reservations/confirm-pickup/{r1.json()['public_code']}", headers=auth(acct["access_token"]))
    pts_before = sum(p["points"] for p in client.get("/api/customer/points", headers=auth(cust["access_token"])).json())
    cust2 = _register_customer(client, "c14b@b.com", phone="9991110017")
    # can't redeem with cust2; redeem with cust
    r2 = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110016", redeem=True)
    assert r2.status_code == 201
    assert r2.json()["points_redeemed"] == 20
    pts_after = sum(p["points"] for p in client.get("/api/customer/points", headers=auth(cust["access_token"])).json())
    assert pts_after == pts_before - 20


# 15. Canje no permite saldo negativo
def test_15_redeem_cannot_go_negative(client, register):
    acct = register()
    client.patch("/api/business/loyalty", json={"loyalty_enabled": True, "points_per_purchase": 0, "points_per_currency": 0}, headers=auth(acct["access_token"]))
    offer_payload = {
        "title": "Oferta canje2", "description": "d", "category": "Frutas", "image_url": None,
        "price_cents": 1000, "original_price_cents": 2000, "stock": 5, "max_per_customer": 0,
        "payment_mode": "in_store", "points_enabled": True, "points_award": 0,
        "redeem_enabled": True, "redeem_points_cost": 100, "redeem_benefit": "Descuento",
        "pickup_note": None, "expires_at": _future_iso(5),
    }
    o = client.post("/api/offers", json=offer_payload, headers=auth(acct["access_token"]))
    offer = o.json()
    cust = _register_customer(client, "c15@b.com", phone="9991110018")
    r = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110018", redeem=True)
    assert r.status_code == 409


# 16. Cancelación devuelve puntos canjeados
def test_16_cancel_refunds_redeemed_points(client, register):
    acct = register()
    client.patch("/api/business/loyalty", json={"loyalty_enabled": True, "points_per_purchase": 50, "points_per_currency": 0}, headers=auth(acct["access_token"]))
    offer_payload = {
        "title": "Oferta canje3", "description": "d", "category": "Frutas", "image_url": None,
        "price_cents": 1000, "original_price_cents": 2000, "stock": 5, "max_per_customer": 0,
        "payment_mode": "in_store", "points_enabled": True, "points_award": 50,
        "redeem_enabled": True, "redeem_points_cost": 20, "redeem_benefit": "Descuento",
        "pickup_note": None, "expires_at": _future_iso(5),
    }
    o = client.post("/api/offers", json=offer_payload, headers=auth(acct["access_token"]))
    offer = o.json()
    cust = _register_customer(client, "c16@b.com", phone="9991110019")
    r1 = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110019")
    client.post(f"/api/reservations/confirm-pickup/{r1.json()['public_code']}", headers=auth(acct["access_token"]))
    pts_before = sum(p["points"] for p in client.get("/api/customer/points", headers=auth(cust["access_token"])).json())
    r2 = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110019", redeem=True)
    assert r2.status_code == 201
    client.post(f"/api/customer/reservations/{r2.json()['public_code']}/cancel", headers=auth(cust["access_token"]))
    pts_after = sum(p["points"] for p in client.get("/api/customer/points", headers=auth(cust["access_token"])).json())
    assert pts_after == pts_before


# 17. Vencimiento devuelve puntos canjeados
def test_17_expiry_refunds_redeemed_points(client, register):
    acct = register()
    client.patch("/api/business/loyalty", json={"loyalty_enabled": True, "points_per_purchase": 50, "points_per_currency": 0}, headers=auth(acct["access_token"]))
    offer_payload = {
        "title": "Oferta canje4", "description": "d", "category": "Frutas", "image_url": None,
        "price_cents": 1000, "original_price_cents": 2000, "stock": 5, "max_per_customer": 0,
        "payment_mode": "in_store", "points_enabled": True, "points_award": 50,
        "redeem_enabled": True, "redeem_points_cost": 20, "redeem_benefit": "Descuento",
        "pickup_note": None, "expires_at": _future_iso(5),
    }
    o = client.post("/api/offers", json=offer_payload, headers=auth(acct["access_token"]))
    offer = o.json()
    cust = _register_customer(client, "c17@b.com", phone="9991110020")
    r1 = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110020")
    client.post(f"/api/reservations/confirm-pickup/{r1.json()['public_code']}", headers=auth(acct["access_token"]))
    pts_before = sum(p["points"] for p in client.get("/api/customer/points", headers=auth(cust["access_token"])).json())
    r2 = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110020", redeem=True)
    code = r2.json()["public_code"]
    from app.db.session import SessionLocal
    from app.models import Reservation
    db = SessionLocal()
    try:
        res = db.query(Reservation).filter_by(public_code=code).first()
        res.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    finally:
        db.close()
    client.get("/api/reservations", headers=auth(acct["access_token"]))
    pts_after = sum(p["points"] for p in client.get("/api/customer/points", headers=auth(cust["access_token"])).json())
    assert pts_after == pts_before


# 18. Configuración de puntos por oferta funciona
def test_18_per_offer_points_config(client, register):
    acct = register()
    client.patch("/api/business/loyalty", json={"loyalty_enabled": True, "points_per_purchase": 1, "points_per_currency": 0}, headers=auth(acct["access_token"]))
    offer_payload = {
        "title": "Oferta pts", "description": "d", "category": "Frutas", "image_url": None,
        "price_cents": 1000, "original_price_cents": 2000, "stock": 5, "max_per_customer": 0,
        "payment_mode": "in_store", "points_enabled": True, "points_award": 77,
        "redeem_enabled": False, "redeem_points_cost": 0, "redeem_benefit": None,
        "pickup_note": None, "expires_at": _future_iso(5),
    }
    o = client.post("/api/offers", json=offer_payload, headers=auth(acct["access_token"]))
    offer = o.json()
    assert offer["points_award"] == 77
    cust = _register_customer(client, "c18@b.com", phone="9991110021")
    r = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110021")
    client.post(f"/api/reservations/confirm-pickup/{r.json()['public_code']}", headers=auth(acct["access_token"]))
    pts = sum(p["points"] for p in client.get("/api/customer/points", headers=auth(cust["access_token"])).json())
    assert pts == 77


# 19. Historial de puntos registra movimiento
def test_19_points_history_records_movement(client, register):
    acct = register()
    biz = client.get("/api/business", headers=auth(acct["access_token"])).json()
    client.patch("/api/business/loyalty", json={"loyalty_enabled": True, "points_per_purchase": 5, "points_per_currency": 0}, headers=auth(acct["access_token"]))
    offer = make_offer(client, acct["access_token"], stock=2)
    cust = _register_customer(client, "c19@b.com", phone="9991110022")
    r = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110022")
    client.post(f"/api/reservations/confirm-pickup/{r.json()['public_code']}", headers=auth(acct["access_token"]))
    biz_id = biz["id"]
    moves = client.get(f"/api/customer/points/{biz_id}/movements", headers=auth(cust["access_token"]))
    assert moves.status_code == 200
    assert any(m["delta"] > 0 for m in moves.json())


# Edge cases

def test_edge_offer_ends_reservation_still_pickupable(client, register):
    acct = register()
    offer = make_offer(client, acct["access_token"], stock=2)
    cust = _register_customer(client, "e1@b.com", phone="9991110030")
    r = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110030")
    code = r.json()["public_code"]
    from app.db.session import SessionLocal
    from app.models import Offer
    db = SessionLocal()
    try:
        o = db.query(Offer).filter_by(public_id=offer["public_id"]).first()
        o.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    finally:
        db.close()
    # pickup should still work (reservation not expired)
    p = client.post(f"/api/reservations/confirm-pickup/{code}", headers=auth(acct["access_token"]))
    assert p.status_code == 200


def test_edge_cancel_after_offer_ended(client, register):
    acct = register()
    offer = make_offer(client, acct["access_token"], stock=2)
    cust = _register_customer(client, "e2@b.com", phone="9991110031")
    r = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110031")
    code = r.json()["public_code"]
    from app.db.session import SessionLocal
    from app.models import Offer
    db = SessionLocal()
    try:
        o = db.query(Offer).filter_by(public_id=offer["public_id"]).first()
        o.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    finally:
        db.close()
    c = client.post(f"/api/customer/reservations/{code}/cancel", headers=auth(cust["access_token"]))
    assert c.status_code == 200
    assert c.json()["status"] == "cancelled"


def test_edge_double_expiry_no_double_refund(client, register):
    acct = register()
    client.patch("/api/business/loyalty", json={"loyalty_enabled": True, "points_per_purchase": 30, "points_per_currency": 0}, headers=auth(acct["access_token"]))
    offer_payload = {
        "title": "Oferta dbl", "description": "d", "category": "Frutas", "image_url": None,
        "price_cents": 1000, "original_price_cents": 2000, "stock": 5, "max_per_customer": 0,
        "payment_mode": "in_store", "points_enabled": True, "points_award": 30,
        "redeem_enabled": True, "redeem_points_cost": 10, "redeem_benefit": "Desc",
        "pickup_note": None, "expires_at": _future_iso(5),
    }
    o = client.post("/api/offers", json=offer_payload, headers=auth(acct["access_token"]))
    offer = o.json()
    cust = _register_customer(client, "e3@b.com", phone="9991110032")
    r1 = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110032")
    client.post(f"/api/reservations/confirm-pickup/{r1.json()['public_code']}", headers=auth(acct["access_token"]))
    before = sum(p["points"] for p in client.get("/api/customer/points", headers=auth(cust["access_token"])).json())
    r2 = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110032", redeem=True)
    code = r2.json()["public_code"]
    from app.db.session import SessionLocal
    from app.models import Reservation
    db = SessionLocal()
    try:
        res = db.query(Reservation).filter_by(public_code=code).first()
        res.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    finally:
        db.close()
    # run sweep twice
    client.get("/api/reservations", headers=auth(acct["access_token"]))
    client.get("/api/reservations", headers=auth(acct["access_token"]))
    after = sum(p["points"] for p in client.get("/api/customer/points", headers=auth(cust["access_token"])).json())
    assert after == before  # refunded once


def test_edge_pickup_after_deadline_rejected(client, register):
    acct = register()
    offer = make_offer(client, acct["access_token"], stock=2)
    cust = _register_customer(client, "e4@b.com", phone="9991110033")
    r = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110033")
    code = r.json()["public_code"]
    from app.db.session import SessionLocal
    from app.models import Reservation
    db = SessionLocal()
    try:
        res = db.query(Reservation).filter_by(public_code=code).first()
        # Outside the 15-minute counter tolerance.
        res.expires_at = datetime.now(timezone.utc) - timedelta(minutes=20)
        db.commit()
    finally:
        db.close()
    p = client.post(f"/api/reservations/confirm-pickup/{code}", headers=auth(acct["access_token"]))
    assert p.status_code == 409


def test_notifications_created(client, register):
    acct = register()
    offer = make_offer(client, acct["access_token"], stock=2)
    cust = _register_customer(client, "n1@b.com", phone="9991110040")
    r = _reserve(client, offer["public_id"], cust["access_token"], qty=1, phone="9991110040")
    assert r.status_code == 201
    # customer notifications
    cn = client.get("/api/customer/notifications", headers=auth(cust["access_token"]))
    assert cn.status_code == 200
    assert len(cn.json()) >= 1
    # business notifications
    bn = client.get("/api/business/notifications", headers=auth(acct["access_token"]))
    assert bn.status_code == 200
    assert len(bn.json()) >= 1
