"""Reglas de visibilidad del catálogo público para ``?demo=``.

- ``demo=false`` (producción): solo comercios/ofertas reales.
- ``demo=true`` (staging/demostración): comercios/ofertas reales **y** demo,
  mostrando primero los reales.
"""

from app.db.session import SessionLocal
from app.models import Business
from conftest import auth, make_offer


def _set_demo(business_id: int, is_demo: bool = True) -> str:
    db = SessionLocal()
    try:
        business = db.get(Business, business_id)
        assert business is not None
        business.is_demo = is_demo
        db.commit()
        db.refresh(business)
        return business.slug
    finally:
        db.close()


def _business(client, token: str) -> dict:
    response = client.get("/api/business", headers=auth(token))
    assert response.status_code == 200, response.text
    return response.json()


def _set_colony(client, token: str, colony: str) -> None:
    response = client.patch("/api/business", json={"colony": colony}, headers=auth(token))
    assert response.status_code == 200, response.text


def test_demo_catalog_is_hidden_by_default(client, register):
    account = register(business_name="Frutería Demo")
    token = account["access_token"]
    business = _business(client, token)
    offer = make_offer(client, token, title="Mango demo")
    slug = _set_demo(business["id"])

    default_page = client.get("/api/public/offers").json()
    assert all(item["public_id"] != offer["public_id"] for item in default_page["items"])

    demo_page = client.get("/api/public/offers", params={"demo": "true"}).json()
    assert any(item["public_id"] == offer["public_id"] for item in demo_page["items"])

    default_colonies = client.get("/api/public/offers/colonies").json()
    demo_colonies = client.get("/api/public/offers/colonies", params={"demo": "true"}).json()
    assert business["colony"] not in default_colonies
    assert business["colony"] in demo_colonies

    assert client.get(f"/api/public/offers/{offer['public_id']}").status_code == 404
    demo_detail = client.get(
        f"/api/public/offers/{offer['public_id']}", params={"demo": "true"}
    )
    assert demo_detail.status_code == 200
    assert demo_detail.json()["public_id"] == offer["public_id"]

    assert client.get(f"/api/public/businesses/{slug}").status_code == 404
    demo_business = client.get(
        f"/api/public/businesses/{slug}", params={"demo": "true"}
    )
    assert demo_business.status_code == 200
    assert demo_business.json()["business"]["slug"] == slug
    assert demo_business.json()["offers"]["total"] == 1


def test_demo_true_combines_real_and_demo_and_prioritizes_real(client, register):
    demo_colony = "Colonia Demo"
    real_colony = "Colonia Real"

    demo_account = register(business_name="Frutería Demo mixta")
    demo_token = demo_account["access_token"]
    demo_business = _business(client, demo_token)
    _set_colony(client, demo_token, demo_colony)
    demo_offer = make_offer(client, demo_token, title="Mango demo mixto")
    demo_slug = _set_demo(demo_business["id"])

    real_account = register(business_name="Frutería Real mixta")
    real_token = real_account["access_token"]
    _set_colony(client, real_token, real_colony)
    real_business = _business(client, real_token)
    real_offer = make_offer(client, real_token, title="Mango real mixto")

    # --- demo=false: solo el catálogo real ---
    default_page = client.get("/api/public/offers").json()
    default_ids = [item["public_id"] for item in default_page["items"]]
    assert real_offer["public_id"] in default_ids
    assert demo_offer["public_id"] not in default_ids

    default_colonies = client.get("/api/public/offers/colonies").json()
    assert real_colony in default_colonies
    assert demo_colony not in default_colonies

    assert client.get(f"/api/public/offers/{real_offer['public_id']}").status_code == 200
    assert client.get(f"/api/public/offers/{demo_offer['public_id']}").status_code == 404

    assert client.get(f"/api/public/businesses/{real_business['slug']}").status_code == 200
    assert client.get(f"/api/public/businesses/{demo_slug}").status_code == 404

    # --- demo=true: mezcla real + demo, con las ofertas reales primero ---
    demo_page = client.get("/api/public/offers", params={"demo": "true"}).json()
    demo_ids = [item["public_id"] for item in demo_page["items"]]
    assert real_offer["public_id"] in demo_ids
    assert demo_offer["public_id"] in demo_ids
    assert demo_ids.index(real_offer["public_id"]) < demo_ids.index(demo_offer["public_id"])

    demo_colonies = client.get("/api/public/offers/colonies", params={"demo": "true"}).json()
    assert real_colony in demo_colonies
    assert demo_colony in demo_colonies

    real_detail = client.get(
        f"/api/public/offers/{real_offer['public_id']}", params={"demo": "true"}
    )
    assert real_detail.status_code == 200
    demo_detail = client.get(
        f"/api/public/offers/{demo_offer['public_id']}", params={"demo": "true"}
    )
    assert demo_detail.status_code == 200

    real_store = client.get(
        f"/api/public/businesses/{real_business['slug']}", params={"demo": "true"}
    )
    assert real_store.status_code == 200
    assert real_store.json()["offers"]["total"] == 1
    demo_store = client.get(
        f"/api/public/businesses/{demo_slug}", params={"demo": "true"}
    )
    assert demo_store.status_code == 200
    assert demo_store.json()["offers"]["total"] == 1


def test_demo_can_confirm_pickup_but_stays_read_only(client, register):
    account = register(business_name="Frutería Demo QR")
    token = account["access_token"]
    offer = make_offer(client, token, title="Mango con QR")
    customer = client.post(
        "/api/customer/auth/register",
        json={
            "email": "qr.demo@baaux.mx",
            "password": "demo1234",
            "full_name": "Cliente QR",
            "phone": "9991110099",
        },
    )
    assert customer.status_code == 201, customer.text
    reservation = client.post(
        f"/api/public/offers/{offer['public_id']}/reservations",
        json={
            "customer_name": "Cliente QR",
            "customer_phone": "9991110099",
            "quantity": 1,
        },
        headers=auth(customer.json()["access_token"]),
    )
    assert reservation.status_code == 201, reservation.text

    business = client.get("/api/business", headers=auth(token)).json()
    _set_demo(business["id"])

    confirmed = client.post(
        f"/api/reservations/confirm-pickup/{reservation.json()['public_code']}",
        headers=auth(token),
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "picked_up"

    blocked = client.patch(
        f"/api/offers/{offer['id']}", json={"stock": 1}, headers=auth(token)
    )
    assert blocked.status_code == 403
