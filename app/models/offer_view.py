from datetime import datetime

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, UTCDateTime, utcnow


class OfferView(Base):
    __tablename__ = "offer_views"

    id: Mapped[int] = mapped_column(primary_key=True)
    offer_id: Mapped[int] = mapped_column(ForeignKey("offers.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(30), default="link")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)

    offer: Mapped["Offer"] = relationship(back_populates="views")  # noqa: F821
