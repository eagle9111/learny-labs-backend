"""add user age and parental consent

Revision ID: e1f2a3b4c5d6
Revises: d1e2f3a4b5c6
Create Date: 2026-10-04 01:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e1f2a3b4c5d6'
down_revision: Union[str, None] = 'd1e2f3a4b5c6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_cols = [c['name'] for c in inspector.get_columns('users')]

    if 'age' not in existing_cols:
        op.add_column('users', sa.Column('age', sa.Integer(), nullable=True))
    if 'is_minor' not in existing_cols:
        op.add_column('users', sa.Column('is_minor', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    if 'parental_consent_granted' not in existing_cols:
        op.add_column('users', sa.Column('parental_consent_granted', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    if 'parent_email' not in existing_cols:
        op.add_column('users', sa.Column('parent_email', sa.String(), nullable=True))
    if 'consent_recorded_at' not in existing_cols:
        op.add_column('users', sa.Column('consent_recorded_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_cols = [c['name'] for c in inspector.get_columns('users')]

    if 'consent_recorded_at' in existing_cols:
        op.drop_column('users', 'consent_recorded_at')
    if 'parent_email' in existing_cols:
        op.drop_column('users', 'parent_email')
    if 'parental_consent_granted' in existing_cols:
        op.drop_column('users', 'parental_consent_granted')
    if 'is_minor' in existing_cols:
        op.drop_column('users', 'is_minor')
    if 'age' in existing_cols:
        op.drop_column('users', 'age')
