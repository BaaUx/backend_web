from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_business
from app.db.session import get_db
from app.models import Business
from app.schemas.dashboard import AnalyticsOut, DashboardOut
from app.services import stats as stats_service

router = APIRouter(tags=["Métricas"])


@router.get("/dashboard", response_model=DashboardOut)
def get_dashboard(
    business: Business = Depends(get_current_business), db: Session = Depends(get_db)
):
    return stats_service.dashboard(db, business.id)


@router.get("/analytics", response_model=AnalyticsOut)
def get_analytics(
    days: int = Query(default=30, ge=1, le=365),
    business: Business = Depends(get_current_business),
    db: Session = Depends(get_db),
):
    return stats_service.analytics(db, business.id, days)
