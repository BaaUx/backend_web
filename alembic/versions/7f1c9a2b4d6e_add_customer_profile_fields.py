"""Add customer profile fields

Revision ID: 7f1c9a2b4d6e
Revises: 8dd19644a4f4
Create Date: 2026-11-25 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '7f1c9a2b4d6e'
down_revision: Union[str, None] = '8dd19644a4f4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('customers', sa.Column('address', sa.String(length=255), nullable=True))
    op.add_column('customers', sa.Column('city', sa.String(length=120), nullable=True))


def downgrade() -> None:
    op.drop_column('customers', 'city')
    op.drop_column('customers', 'address')
