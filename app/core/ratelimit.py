import time
from collections import defaultdict

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import settings

_hits: dict[str, list[float]] = defaultdict(list)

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
    "/api/reservations": (60, 60),
}


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if settings.environment == "test":
            return await call_next(request)
        limit_cfg = LIMITS.get(path)
        if not limit_cfg and (path.startswith("/api/admin/") or path.startswith("/api/superadmin/")):
            limit_cfg = (120, 60)
        if limit_cfg and request.method in ("POST", "GET", "PATCH", "DELETE"):
            limit, window = limit_cfg
            key = f"{request.client.host if request.client else 'unknown'}:{path}"
            now = time.time()
            hits = [t for t in _hits[key] if now - t < window]
            if len(hits) >= limit:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Demasiadas solicitudes. Intenta de nuevo en un momento.", "code": "rate_limited"},
                )
            hits.append(now)
            _hits[key] = hits
        return await call_next(request)
