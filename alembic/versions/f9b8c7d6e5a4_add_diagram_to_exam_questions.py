"""add diagram to exam_questions

Revision ID: f9b8c7d6e5a4
Revises: 3d76d0be233b
Create Date: 2026-08-13 14:17:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = 'f9b8c7d6e5a4'
down_revision = 'd54ab597d786'
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.add_column('exam_questions', sa.Column('diagram', postgresql.JSON(astext_type=sa.Text()), nullable=True))

def downgrade() -> None:
    op.drop_column('exam_questions', 'diagram')
