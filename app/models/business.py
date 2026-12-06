from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, UTCDateTime, utcnow


class Business(Base):
    __tablename__ = "businesses"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(140))
    slug: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    category: Mapped[str] = mapped_column(String(60), default="Frutería")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    colony: Mapped[str] = mapped_column(String(120), default="Centro")
    city: Mapped[str] = mapped_column(String(120), default="Mérida")
    state: Mapped[str] = mapped_column(String(120), default="Yucatán")
    phone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    whatsapp: Mapped[str | None] = mapped_column(String(30), nullable=True)
    logo_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    opens_at: Mapped[str | None] = mapped_column(String(5), nullable=True)
    closes_at: Mapped[str | None] = mapped_column(String(5), nullable=True)
    plan: Mapped[str] = mapped_column(String(20), default="pro")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    loyalty_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    points_per_currency: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    points_per_purchase: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    demo_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    owner: Mapped["User"] = relationship(back_populates="business")  # noqa: F821
    offers: Mapped[list["Offer"]] = relationship(back_populates="business", cascade="all, delete-orphan")  # noqa: F821
