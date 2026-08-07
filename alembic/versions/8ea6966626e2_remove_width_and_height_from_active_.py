"""remove width and height from active_board_items

Revision ID: 8ea6966626e2
Revises: b5d4e3f2a109
Create Date: 2026-08-03 17:01:31.513523

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8ea6966626e2'
down_revision: Union[str, Sequence[str], None] = 'b5d4e3f2a109'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_column('active_board_items', 'width')
    op.drop_column('active_board_items', 'height')


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column('active_board_items', sa.Column('width', sa.String(), nullable=True))
    op.add_column('active_board_items', sa.Column('height', sa.String(), nullable=True))
