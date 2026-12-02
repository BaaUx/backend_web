import os
import tempfile

os.environ["DATABASE_URL"] = "sqlite:///./test_baaux.db"
os.environ["ENVIRONMENT"] = "test"
os.environ["SECRET_KEY"] = "test-secret-key-with-at-least-32-bytes"
os.environ["AUTO_CREATE_TABLES"] = "false"
os.environ["SEED_DEMO"] = "false"
os.environ["UPLOAD_DIR"] = tempfile.mkdtemp(prefix="baaux-uploads-")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db.base import Base  # noqa: E402
from app.db.session import engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def clean_database():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def register(client):
    counter = {"value": 0}

    def _register(email: str | None = None, business_name: str | None = None) -> dict:
        counter["value"] += 1
        index = counter["value"]
        response = client.post(
            "/api/auth/register",
            json={
                "email": email or f"user{index}@baaux.mx",
                "password": "demo1234",
                "full_name": f"Usuario {index}",
                "business_name": business_name or f"Frutería {index}",
                "colony": "Centro",
            },
        )
        assert response.status_code == 201, response.text
        return response.json()

    return _register


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def same_day_expiry() -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    merida_tz = ZoneInfo("America/Merida")
    return datetime.now(merida_tz).replace(hour=23, minute=59, second=59, microsecond=0).isoformat()


def make_offer(client, token: str, **overrides) -> dict:
    payload = {
        "title": "Mango de prueba",
        "description": "Oferta de prueba",
        "category": "Frutas",
        "price_cents": 4500,
        "original_price_cents": 7000,
        "stock": 5,
        "expires_at": same_day_expiry(),
    }
    payload.update(overrides)
    response = client.post("/api/offers", json=payload, headers=auth(token))
    assert response.status_code == 201, response.text
    return response.json()


