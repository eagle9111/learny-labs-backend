"""Remove max_tokens_level from projects

Revision ID: f2a3b4c5d6e7
Revises: e6f7a8b9c0d1
Create Date: 2026-08-22 13:58:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'f2a3b4c5d6e7'
down_revision: Union[str, Sequence[str], None] = 'e6f7a8b9c0d1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: drop max_tokens_level column."""
    op.drop_column('projects', 'max_tokens_level')


def downgrade() -> None:
    """Downgrade schema: re-add max_tokens_level column."""
    token_level_enum = sa.Enum('SHORT', 'MEDIUM', 'LONG', name='tokenmanagementlevel')
    token_level_enum.create(op.get_bind(), checkfirst=True)
    op.add_column('projects', sa.Column('max_tokens_level', token_level_enum, server_default='MEDIUM', nullable=False))
