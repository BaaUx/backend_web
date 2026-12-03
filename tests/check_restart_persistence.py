"""
Standalone restart-persistence check (requires runnable local backend env).
Run: python tests/check_restart_persistence.py
It starts uvicorn on a temp sqlite DB, creates reservation, stops, restarts, verifies.
"""
import os, subprocess, time, tempfile, sys
from datetime import datetime, timedelta, timezone
import httpx

ROOT = os.path.dirname(os.path.dirname(__file__))
DB = os.path.join(ROOT, "test_restart.db")


def start(env):
    return subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", "8765"],
        cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )


def wait_up():
    for _ in range(60):
        try:
            r = httpx.get("http://127.0.0.1:8765/api/health", timeout=1)
            if r.status_code == 200:
                return True
        except Exception:
            time.sleep(0.5)
    return False


def main():
    if os.path.exists(DB):
        os.remove(DB)
    env = os.environ.copy()
    env.update({
        "DATABASE_URL": "sqlite:///./test_restart.db",
        "ENVIRONMENT": "test",
        "SECRET_KEY": "test-secret-key-with-at-least-32-bytes",
        "AUTO_CREATE_TABLES": "true",
        "SEED_DEMO": "false",
        "UPLOAD_DIR": tempfile.mkdtemp(),
    })

    p = start(env)
    assert wait_up(), "backend did not start"
    with httpx.Client(base_url="http://127.0.0.1:8765", timeout=10) as c:
        reg = c.post("/api/auth/register", json={"email": "o@r.com", "password": "demo1234", "full_name": "Owner", "business_name": "Neg"}).json()
        h = {"Authorization": f"Bearer {reg['access_token']}"}
        try:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo("America/Merida")
        except Exception:
            tz = timezone(timedelta(hours=-6))
        exp = datetime.now(tz).replace(hour=23, minute=59, second=59, microsecond=0).isoformat()
        off = c.post("/api/offers", json={"title": "Oferta", "description": "d", "category": "Frutas", "image_url": None, "price_cents": 1000, "original_price_cents": 2000, "stock": 2, "max_per_customer": 0, "payment_mode": "in_store", "points_enabled": True, "points_award": 0, "redeem_enabled": False, "redeem_points_cost": 0, "redeem_benefit": None, "pickup_note": None, "expires_at": exp}, headers=h).json()
        cust = c.post("/api/customer/auth/register", json={"email": "c@r.com", "password": "demo1234", "full_name": "Cli", "phone": "9991112233"}).json()
        ch = {"Authorization": f"Bearer {cust['access_token']}"}
        res = c.post(f"/api/public/offers/{off['public_id']}/reservations", json={"customer_name": "Cli", "customer_phone": "9991112233", "quantity": 1}, headers=ch).json()
        code = res["public_code"]
        expires = res["expires_at"]
    p.terminate()
    try:
        p.wait(timeout=10)
    except Exception:
        p.kill()

    p2 = start(env)
    assert wait_up(), "backend did not restart"
    with httpx.Client(base_url="http://127.0.0.1:8765", timeout=10) as c:
        r = c.get(f"/api/public/reservations/{code}")
        assert r.status_code == 200
        body = r.json()
        assert body["public_code"] == code
        assert body["expires_at"] == expires
        print("restart persistence ok", body["status"])
    p2.terminate()
    try:
        p2.wait(timeout=10)
    except Exception:
        p2.kill()


if __name__ == "__main__":
    main()
