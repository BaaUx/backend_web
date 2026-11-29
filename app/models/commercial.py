from datetime import datetime

from sqlalchemy import Boolean, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UTCDateTime, utcnow


class CommercialConfig(Base):
    """Single-row commercial configuration editable by the SuperAdmin."""

    __tablename__ = "commercial_config"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    monthly_price_cents: Mapped[int] = mapped_column(Integer, default=9900)
    annual_price_cents: Mapped[int] = mapped_column(Integer, default=99000)
    extra_branch_monthly_cents: Mapped[int] = mapped_column(Integer, default=2900)
    extra_branch_annual_cents: Mapped[int] = mapped_column(Integer, default=29000)
    trial_days: Mapped[int] = mapped_column(Integer, default=14)
    demo_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    is_available: Mapped[bool] = mapped_column(Boolean, default=True)
    title: Mapped[str] = mapped_column(String(140), default="Una plataforma. Todas las herramientas.")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    terms: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(Integer, index=True)
    subscription_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    amount_cents: Mapped[int] = mapped_column(Integer)
    concept: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(20), default="confirmed", index=True)
    reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    confirmed_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
