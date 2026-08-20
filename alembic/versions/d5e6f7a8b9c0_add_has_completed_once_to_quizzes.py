"""add has_completed_once to quizzes

Revision ID: d5e6f7a8b9c0
Revises: c4d5e6f7a8b9
Create Date: 2026-08-20 09:55:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd5e6f7a8b9c0'
down_revision: Union[str, None] = 'c4d5e6f7a8b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Add has_completed_once column with default False
    op.add_column(
        'quizzes',
        sa.Column('has_completed_once', sa.Boolean(), server_default=sa.text('false'), nullable=False)
    )

    # 2. Backfill: any quiz that has is_completed = true should have has_completed_once = true
    op.execute("UPDATE quizzes SET has_completed_once = true WHERE is_completed = true")


def downgrade() -> None:
    op.drop_column('quizzes', 'has_completed_once')
