from fastapi import APIRouter

from app.api.routes import admin, auth, branches, business, customer, customer_auth, dashboard, loyalty, notifications, offers, public, push, reservations, superadmin_auth, uploads

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(customer_auth.router)
api_router.include_router(customer.router)
api_router.include_router(business.router)
api_router.include_router(offers.router)
api_router.include_router(reservations.router)
api_router.include_router(dashboard.router)
api_router.include_router(public.router)
api_router.include_router(branches.router)
api_router.include_router(admin.router)
api_router.include_router(superadmin_auth.router)
api_router.include_router(loyalty.router)
api_router.include_router(notifications.router)
api_router.include_router(push.router)
api_router.include_router(uploads.router)


@api_router.get("/health", tags=["Sistema"])
def health() -> dict[str, str]:
    return {"status": "ok", "service": "baaUx API"}
