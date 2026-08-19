"""add is_completed score and percentage to quizzes

Revision ID: b3c4d5e6f7a8
Revises: a2b3c4d5e6f7
Create Date: 2026-08-19 22:35:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b3c4d5e6f7a8'
down_revision: Union[str, Sequence[str], None] = 'a2b3c4d5e6f7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('quizzes', sa.Column('is_completed', sa.Boolean(), nullable=False, server_default='false'))
    op.add_column('quizzes', sa.Column('score', sa.Integer(), nullable=True))
    op.add_column('quizzes', sa.Column('percentage', sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column('quizzes', 'percentage')
    op.drop_column('quizzes', 'score')
    op.drop_column('quizzes', 'is_completed')
