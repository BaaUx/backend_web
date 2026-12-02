from conftest import auth, make_offer, same_day_expiry


def test_field_length_rejected_by_api(client, register):
    token = register()["access_token"]
    long_title = "A" * 200
    r = client.post("/api/offers", json={
        "title": long_title, "price_cents": 100, "original_price_cents": 200,
        "stock": 1, "expires_at": "2030-01-01T00:00:00Z",
    }, headers=auth(token))
    assert r.status_code == 422


def test_phone_must_be_ten_digits(client, register):
    token = register()["access_token"]
    offer = make_offer(client, token)
    customer = client.post("/api/customer/auth/register", json={
        "email": "telefono@baaux.mx", "password": "demo1234", "full_name": "Cliente", "phone": "9991112233",
    })
    customer_token = customer.json()["access_token"]
    r = client.post(f"/api/public/offers/{offer['public_id']}/reservations", json={
        "customer_name": "Cliente", "customer_phone": "12345", "quantity": 1,
        "pickup_at": "2030-01-01T00:00:00Z",
    }, headers=auth(customer_token))
    assert r.status_code == 422


def test_sql_injection_and_xss_payloads_are_stored_safely(client, register):
    token = register()["access_token"]
    payload = "'; DROP TABLE offers; -- <script>alert(1)</script>"
    r = client.post("/api/offers", json={
        "title": payload[:100], "description": payload[:1000],
        "price_cents": 100, "original_price_cents": 200,
        "stock": 1, "expires_at": same_day_expiry(),
    }, headers=auth(token))
    assert r.status_code == 201
    listing = client.get("/api/offers", headers=auth(token)).json()
    assert listing["total"] >= 1


def test_invalid_and_tampered_tokens_rejected(client):
    for token in ["invalid.token.here", "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.bad"]:
        r = client.get("/api/auth/me", headers=auth(token))
        assert r.status_code == 401


def test_tenant_isolation_on_offers(client, register):
    a = register("tenanta@baaux.mx", "Negocio A")
    b = register("tenantb@baaux.mx", "Negocio B")
    offer = make_offer(client, a["access_token"])
    r = client.get(f"/api/offers/{offer['id']}", headers=auth(b["access_token"]))
    assert r.status_code == 404
    r = client.patch(f"/api/offers/{offer['id']}/status", json={"status": "paused"}, headers=auth(b["access_token"]))
    assert r.status_code == 404


def test_upload_rejects_fake_image(client, register):
    token = register()["access_token"]
    r = client.post(
        "/api/uploads/image",
        files={"file": ("malicioso.png", b"<script>alert(1)</script>", "image/png")},
        headers=auth(token),
    )
    assert r.status_code == 422
    assert r.json()["code"] == "invalid_file_content"


def test_security_headers_present(client):
    r = client.get("/api/health")
    assert r.headers.get("X-Content-Type-Options") == "nosniff"
    assert r.headers.get("X-Frame-Options") == "DENY"
    assert "Content-Security-Policy" in r.headers
