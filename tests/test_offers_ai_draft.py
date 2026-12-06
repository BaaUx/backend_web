import json

import pytest

from conftest import auth
from app.db.session import SessionLocal
from app.models import Business
from app.services import ai_offers


class FakeResponse:
    def __init__(self, status_code: int = 200, payload: dict | None = None):
        self.status_code = status_code
        self._payload = payload

    def json(self) -> dict:
        if self._payload is None:
            raise ValueError("invalid json")
        return self._payload


class FakeAsyncClient:
    response = FakeResponse()
    last_request: dict | None = None

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url, params=None, json=None):
        FakeAsyncClient.last_request = {"url": url, "params": params, "json": json}
        return FakeAsyncClient.response


def gemini_payload(draft: dict) -> dict:
    return {
        "candidates": [
            {"content": {"parts": [{"text": json.dumps(draft, ensure_ascii=False)}]}}
        ]
    }


@pytest.fixture(autouse=True)
def fake_gemini(monkeypatch):
    monkeypatch.setattr(ai_offers.settings, "gemini_api_key", "test-gemini-key")
    monkeypatch.setattr(ai_offers.httpx, "AsyncClient", FakeAsyncClient)
    FakeAsyncClient.response = FakeResponse(
        200,
        gemini_payload(
            {
                "title": "Mango Ataulfo 2 kg",
                "description": "Dulce y en su punto, ideal para agua fresca.",
                "original_price_cents": 7000,
                "price_cents": 4500,
                "stock": 24,
                "expires_time_local": "18:00",
            }
        ),
    )
    FakeAsyncClient.last_request = None
    yield


def test_ai_draft_with_text_returns_structured_draft(client, register):
    token = register()["access_token"]

    r = client.post(
        "/api/offers/ai-draft",
        data={"prompt": "Mango de 2 kg a 45 pesos, antes 70, quedan 24 hasta las 6 pm"},
        headers=auth(token),
    )

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["title"] == "Mango Ataulfo 2 kg"
    assert body["description"] == "Dulce y en su punto, ideal para agua fresca."
    assert body["price_cents"] == 4500
    assert body["original_price_cents"] == 7000
    assert body["stock"] == 24
    assert body["expires_time_local"] == "18:00"

    request = FakeAsyncClient.last_request
    assert request is not None
    assert "gemini-2.5-flash" in request["url"]
    assert request["params"]["key"] == "test-gemini-key"
    assert request["json"]["generationConfig"]["responseMimeType"] == "application/json"
    assert "responseSchema" in request["json"]["generationConfig"]


def test_ai_draft_with_image_sends_inline_data(client, register):
    token = register()["access_token"]
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"0" * 24

    r = client.post(
        "/api/offers/ai-draft",
        files={"image": ("producto.png", png_bytes, "image/png")},
        headers=auth(token),
    )

    assert r.status_code == 200, r.text
    parts = FakeAsyncClient.last_request["json"]["contents"][0]["parts"]
    inline = next(part["inline_data"] for part in parts if "inline_data" in part)
    assert inline["mime_type"] == "image/png"
    assert inline["data"]


def test_ai_draft_without_input_returns_400(client, register):
    token = register()["access_token"]

    r = client.post("/api/offers/ai-draft", headers=auth(token))

    assert r.status_code == 400
    assert r.json()["code"] == "ai_input_required"
    assert FakeAsyncClient.last_request is None


def test_ai_draft_without_api_key_returns_503(client, register, monkeypatch):
    monkeypatch.setattr(ai_offers.settings, "gemini_api_key", "")
    token = register()["access_token"]

    r = client.post(
        "/api/offers/ai-draft",
        data={"prompt": "Fresas frescas del día"},
        headers=auth(token),
    )

    assert r.status_code == 503
    assert r.json()["code"] == "ai_not_configured"
    assert FakeAsyncClient.last_request is None


def test_ai_draft_blocked_in_demo_mode(client, register):
    account = register()
    db = SessionLocal()
    try:
        business = db.get(Business, account["business"]["id"])
        business.is_demo = True
        db.commit()
    finally:
        db.close()

    r = client.post(
        "/api/offers/ai-draft",
        data={"prompt": "Mango de temporada"},
        headers=auth(account["access_token"]),
    )

    assert r.status_code == 403
    assert r.json()["code"] == "forbidden"
    assert FakeAsyncClient.last_request is None


def test_ai_draft_rejects_invalid_image_type(client, register):
    token = register()["access_token"]

    r = client.post(
        "/api/offers/ai-draft",
        files={"image": ("animado.gif", b"GIF89a", "image/gif")},
        headers=auth(token),
    )

    assert r.status_code == 422
    assert r.json()["code"] == "invalid_file_type"


def test_ai_draft_rejects_fake_image_signature(client, register):
    token = register()["access_token"]

    r = client.post(
        "/api/offers/ai-draft",
        files={"image": ("falso.png", b"<script>alert(1)</script>", "image/png")},
        headers=auth(token),
    )

    assert r.status_code == 422
    assert r.json()["code"] == "invalid_file_content"


def test_ai_draft_provider_unavailable_returns_503(client, register):
    FakeAsyncClient.response = FakeResponse(500, {})
    token = register()["access_token"]

    r = client.post(
        "/api/offers/ai-draft",
        data={"prompt": "Aguacate Hass 1 kg"},
        headers=auth(token),
    )

    assert r.status_code == 503
    assert r.json()["code"] == "ai_unavailable"


def test_ai_draft_invalid_provider_body_returns_502(client, register):
    FakeAsyncClient.response = FakeResponse(200, {"candidates": []})
    token = register()["access_token"]

    r = client.post(
        "/api/offers/ai-draft",
        data={"prompt": "Plátano dominico"},
        headers=auth(token),
    )

    assert r.status_code == 502
    assert r.json()["code"] == "ai_invalid_response"


def test_ai_draft_enforces_original_price_not_lower_than_price(client, register):
    FakeAsyncClient.response = FakeResponse(
        200,
        gemini_payload(
            {
                "title": "Oferta corregida",
                "price_cents": 5000,
                "original_price_cents": 3000,
                "stock": 0,
            }
        ),
    )
    token = register()["access_token"]

    r = client.post(
        "/api/offers/ai-draft",
        data={"prompt": "Producto con precio inconsistente"},
        headers=auth(token),
    )

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["original_price_cents"] == 5000
    assert body["stock"] is None
    assert body["expires_time_local"] is None
