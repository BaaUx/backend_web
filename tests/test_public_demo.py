"""Demo businesses stay out of the public catalog unless ``?demo=true`` is sent."""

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


def test_demo_catalog_is_hidden_by_default(client, register):
    account = register(business_name="Frutería Demo")
    token = account["access_token"]
    business = client.get("/api/business", headers=auth(token)).json()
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


def test_real_business_stays_visible_by_default(client, register):
    account = register(business_name="Frutería Real")
    token = account["access_token"]
    offer = make_offer(client, token, title="Mango real")

    default_page = client.get("/api/public/offers").json()
    assert any(item["public_id"] == offer["public_id"] for item in default_page["items"])

    demo_page = client.get("/api/public/offers", params={"demo": "true"}).json()
    assert all(item["public_id"] != offer["public_id"] for item in demo_page["items"])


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
