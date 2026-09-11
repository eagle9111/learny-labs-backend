"""add_fair_usage_flag_to_sessions

Revision ID: a4b5c6d7e8f9
Revises: 2a3b4c5d6e7f
Create Date: 2026-09-11 22:57:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a4b5c6d7e8f9'
down_revision: Union[str, Sequence[str], None] = '2a3b4c5d6e7f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add fair usage flag columns to sessions table."""
    op.add_column('sessions', sa.Column('is_flagged', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('sessions', sa.Column('flag_reason', sa.String(), nullable=True))
    op.add_column('sessions', sa.Column('flagged_at', sa.DateTime(), nullable=True))


def downgrade() -> None:
    """Remove fair usage flag columns from sessions table."""
    op.drop_column('sessions', 'flagged_at')
    op.drop_column('sessions', 'flag_reason')
    op.drop_column('sessions', 'is_flagged')
