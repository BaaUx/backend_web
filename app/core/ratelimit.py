import re
import time
from collections import defaultdict

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import settings

_hits: dict[str, list[float]] = defaultdict(list)
_last_cleanup = 0.0
_CLEANUP_INTERVAL = 300.0
_MAX_WINDOW = 3600.0

# Exact match limits.
LIMITS = {
    "/api/auth/login": (10, 60),
    "/api/auth/register": (5, 60),
    "/api/customer/auth/login": (10, 60),
    "/api/customer/auth/register": (5, 60),
    "/api/customer/auth/reset-request": (3, 300),
    "/api/customer/auth/reset": (5, 300),
    "/api/public/contract-requests": (5, 300),
    "/api/reservations/lookup": (60, 60),
    "/api/uploads/image": (20, 60),
    "/api/offers": (60, 60),
    "/api/offers/ai-draft": (10, 60),
    "/api/reservations": (60, 60),
}

# Parameterized routes that must also be protected (path -> (limit, window seconds)).
PATTERN_LIMITS: list[tuple[re.Pattern[str], tuple[int, int]]] = [
    (re.compile(r"^/api/public/offers/[^/]+/reservations$"), (30, 60)),
    (re.compile(r"^/api/public/offers/[^/]+$"), (120, 60)),
    (re.compile(r"^/api/public/reservations/[^/]+$"), (120, 60)),
    (re.compile(r"^/api/customer/reservations/[^/]+/cancel$"), (30, 60)),
    (re.compile(r"^/api/reservations/confirm-pickup/[^/]+$"), (60, 60)),
]


def _resolve_limit(path: str) -> tuple[int, int] | None:
    exact = LIMITS.get(path)
    if exact:
        return exact
    for pattern, cfg in PATTERN_LIMITS:
        if pattern.match(path):
            return cfg
    return None


def _cleanup(now: float) -> None:
    """Drop per-key buckets whose timestamps are all older than the largest window."""
    stale = [key for key, stamps in _hits.items() if not stamps or now - max(stamps) > _MAX_WINDOW]
    for key in stale:
        _hits.pop(key, None)


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        global _last_cleanup
        path = request.url.path
        if settings.environment == "test":
            return await call_next(request)
        limit_cfg = _resolve_limit(path)
        if not limit_cfg and (path.startswith("/api/admin/") or path.startswith("/api/superadmin/")):
            limit_cfg = (120, 60)
        if limit_cfg and request.method in ("POST", "GET", "PATCH", "DELETE"):
            limit, window = limit_cfg
            key = f"{request.client.host if request.client else 'unknown'}:{path}"
            now = time.time()
            if now - _last_cleanup > _CLEANUP_INTERVAL:
                _cleanup(now)
                _last_cleanup = now
            hits = [t for t in _hits[key] if now - t < window]
            if len(hits) >= limit:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Demasiadas solicitudes. Intenta de nuevo en un momento.", "code": "rate_limited"},
                )
            hits.append(now)
            _hits[key] = hits
        return await call_next(request)
