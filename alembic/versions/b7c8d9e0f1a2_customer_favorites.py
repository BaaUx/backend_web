"""customer_favorites

Revision ID: b7c8d9e0f1a2
Revises: e373e2737def
Create Date: 2026-12-02 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from app.db.base import UTCDateTime

revision: str = "b7c8d9e0f1a2"
down_revision: Union[str, None] = "e373e2737def"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "customer_favorites",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("offer_id", sa.Integer(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["offer_id"], ["offers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("customer_id", "offer_id", name="uq_customer_favorite"),
    )
    op.create_index(op.f("ix_customer_favorites_customer_id"), "customer_favorites", ["customer_id"], unique=False)
    op.create_index(op.f("ix_customer_favorites_offer_id"), "customer_favorites", ["offer_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_customer_favorites_offer_id"), table_name="customer_favorites")
    op.drop_index(op.f("ix_customer_favorites_customer_id"), table_name="customer_favorites")
    op.drop_table("customer_favorites")
