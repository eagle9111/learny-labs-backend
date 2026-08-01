"""Add ping and session timeouts to project

Revision ID: 2cb75c065a4e
Revises: 084b68029a03
Create Date: 2026-08-01 15:56:55.787084

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '2cb75c065a4e'
down_revision: Union[str, Sequence[str], None] = '084b68029a03'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('projects', sa.Column('ping_timeout_seconds', sa.Integer(), server_default='8', nullable=False))
    op.add_column('projects', sa.Column('session_timeout_seconds', sa.Integer(), server_default='25', nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('projects', 'session_timeout_seconds')
    op.drop_column('projects', 'ping_timeout_seconds')
