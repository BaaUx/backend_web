"""offer points config

Revision ID: c1d2e3f4a5b6
Revises: b7c8d9e0f1a2
Create Date: 2026-12-02 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c1d2e3f4a5b6"
down_revision: Union[str, None] = "b7c8d9e0f1a2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("offers", sa.Column("points_enabled", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("offers", sa.Column("points_award", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("offers", sa.Column("redeem_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("offers", sa.Column("redeem_points_cost", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("offers", sa.Column("redeem_benefit", sa.String(length=255), nullable=True))


def downgrade() -> None:
    op.drop_column("offers", "redeem_benefit")
    op.drop_column("offers", "redeem_points_cost")
    op.drop_column("offers", "redeem_enabled")
    op.drop_column("offers", "points_award")
    op.drop_column("offers", "points_enabled")
