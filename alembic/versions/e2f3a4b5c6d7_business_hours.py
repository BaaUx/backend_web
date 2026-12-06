"""business hours and web push subscriptions

Revision ID: e2f3a4b5c6d7
Revises: d1e2f3a4b5c6
Create Date: 2026-12-05 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "e2f3a4b5c6d7"
down_revision: Union[str, None] = "d1e2f3a4b5c6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("businesses", sa.Column("opens_at", sa.String(length=5), nullable=True))
    op.add_column("businesses", sa.Column("closes_at", sa.String(length=5), nullable=True))

    op.create_table(
        "push_subscriptions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column(
            "business_id",
            sa.Integer(),
            sa.ForeignKey("businesses.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "customer_id",
            sa.Integer(),
            sa.ForeignKey("customers.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("endpoint", sa.String(length=500), nullable=False),
        sa.Column("p256dh", sa.String(length=255), nullable=False),
        sa.Column("auth", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_push_subscriptions_role", "push_subscriptions", ["role"])
    op.create_index("ix_push_subscriptions_business_id", "push_subscriptions", ["business_id"])
    op.create_index("ix_push_subscriptions_customer_id", "push_subscriptions", ["customer_id"])
    op.create_index(
        "ix_push_subscriptions_endpoint", "push_subscriptions", ["endpoint"], unique=True
    )


def downgrade() -> None:
    op.drop_index("ix_push_subscriptions_endpoint", table_name="push_subscriptions")
    op.drop_index("ix_push_subscriptions_customer_id", table_name="push_subscriptions")
    op.drop_index("ix_push_subscriptions_business_id", table_name="push_subscriptions")
    op.drop_index("ix_push_subscriptions_role", table_name="push_subscriptions")
    op.drop_table("push_subscriptions")

    op.drop_column("businesses", "closes_at")
    op.drop_column("businesses", "opens_at")
