"""Add password reset fields

Revision ID: 2c8e4a6f1b3d
Revises: 11d159f0bffe
Create Date: 2026-11-25 01:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from app.db.base import UTCDateTime

revision: str = '2c8e4a6f1b3d'
down_revision: Union[str, None] = '11d159f0bffe'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('customers', sa.Column('reset_token', sa.String(length=64), nullable=True))
    op.add_column('customers', sa.Column('reset_expires', UTCDateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column('customers', 'reset_expires')
    op.drop_column('customers', 'reset_token')
