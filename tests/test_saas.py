from conftest import auth, make_offer, same_day_expiry
from app.db.session import SessionLocal
from app.models import Branch, SuperAdmin


def _make_superadmin(client):
    db = SessionLocal()
    try:
        db.add(SuperAdmin(email="saasadmin@baaux.mx", password_hash="", full_name="Admin SaaS", is_active=True))
        db.commit()
    finally:
        db.close()
    from app.core.security import hash_password
    db = SessionLocal()
    try:
        admin = db.query(SuperAdmin).filter(SuperAdmin.email == "saasadmin@baaux.mx").first()
        admin.password_hash = hash_password("admin1234")
        db.commit()
    finally:
        db.close()
    return client.post("/api/superadmin/auth/login", json={"email": "saasadmin@baaux.mx", "password": "admin1234"}).json()["access_token"]


def test_superadmin_separate_identity_and_global_access(client, register):
    admin_token = _make_superadmin(client)
    r = client.get("/api/superadmin/auth/me", headers=auth(admin_token))
    assert r.status_code == 200
    assert r.json()["type"] == "superadmin"
    r = client.get("/api/admin/summary", headers=auth(admin_token))
    assert r.status_code == 200
    r = client.get("/api/superadmin/branches", headers=auth(admin_token))
    assert r.status_code == 200

    owner = register()
    r = client.get("/api/admin/summary", headers=auth(owner["access_token"]))
    assert r.status_code == 401


def test_branches_are_isolated_and_inherited(client, register):
    a = register("brancha@baaux.mx", "Negocio A")
    b = register("branchb@baaux.mx", "Negocio B")
    ta, tb = a["access_token"], b["access_token"]

    ba = client.post("/api/business/branches", json={"name": "Sucursal A"}, headers=auth(ta)).json()
    bb = client.post("/api/business/branches", json={"name": "Sucursal B"}, headers=auth(tb)).json()
    assert client.get("/api/business/branches", headers=auth(ta)).json()[0]["id"] == ba["id"]

    r = client.post(f"/api/business/branches/{bb['id']}/status", json={"is_active": False}, headers=auth(ta))
    assert r.status_code == 404

    offer = make_offer(client, ta, branch_id=ba["id"])
    assert offer["branch_id"] == ba["id"]

    wrong = client.post("/api/offers", json={
        "title": "Oferta ajena", "price_cents": 100, "original_price_cents": 200,
        "stock": 1, "branch_id": bb["id"],
        "expires_at": same_day_expiry(),
    }, headers=auth(ta))
    assert wrong.status_code == 409
    assert wrong.json()["code"] == "invalid_branch"
