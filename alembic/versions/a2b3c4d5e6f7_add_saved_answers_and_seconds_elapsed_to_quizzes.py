"""add saved_answers and seconds_elapsed to quizzes

Revision ID: a2b3c4d5e6f7
Revises: f1e2d3c4b5a6
Create Date: 2026-08-19 22:10:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a2b3c4d5e6f7'
down_revision: Union[str, Sequence[str], None] = 'f1e2d3c4b5a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('quizzes', sa.Column('saved_answers', sa.JSON(), nullable=True, server_default='{}'))
    op.add_column('quizzes', sa.Column('seconds_elapsed', sa.Integer(), nullable=False, server_default='0'))


def downgrade() -> None:
    op.drop_column('quizzes', 'seconds_elapsed')
    op.drop_column('quizzes', 'saved_answers')
