from datetime import datetime

from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, UTCDateTime, utcnow


class Offer(Base):
    __tablename__ = "offers"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), index=True)
    branch_id: Mapped[int | None] = mapped_column(ForeignKey("branches.id", ondelete="SET NULL"), nullable=True, index=True)
    public_id: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(140))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str] = mapped_column(String(60), default="Frutas")
    image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    price_cents: Mapped[int] = mapped_column(Integer)
    original_price_cents: Mapped[int] = mapped_column(Integer)
    stock: Mapped[int] = mapped_column(Integer, default=0)
    max_per_customer: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    payment_mode: Mapped[str] = mapped_column(String(20), default="in_store", server_default="in_store", index=True)
    points_enabled: Mapped[bool] = mapped_column(default=True, server_default="1")
    points_award: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    redeem_enabled: Mapped[bool] = mapped_column(default=False, server_default="0")
    redeem_points_cost: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    redeem_benefit: Mapped[str | None] = mapped_column(String(255), nullable=True)
    starts_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    pickup_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    business: Mapped["Business"] = relationship(back_populates="offers")  # noqa: F821
    reservations: Mapped[list["Reservation"]] = relationship(  # noqa: F821
        back_populates="offer", cascade="all, delete-orphan"
    )
    views: Mapped[list["OfferView"]] = relationship(back_populates="offer", cascade="all, delete-orphan")
