"""Add max_tokens_level to projects

Revision ID: 4d8e92a10b12
Revises: 2cb75c065a4e
Create Date: 2026-08-01 21:16:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '4d8e92a10b12'
down_revision: Union[str, Sequence[str], None] = '2cb75c065a4e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    token_level_enum = sa.Enum('SHORT', 'MEDIUM', 'LONG', name='tokenmanagementlevel')
    token_level_enum.create(op.get_bind(), checkfirst=True)
    op.add_column('projects', sa.Column('max_tokens_level', token_level_enum, server_default='MEDIUM', nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('projects', 'max_tokens_level')
