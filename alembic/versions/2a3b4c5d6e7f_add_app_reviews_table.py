"""add_app_reviews_table

Revision ID: 2a3b4c5d6e7f
Revises: 1a2b3c4d5e6f
Create Date: 2026-09-09 22:50:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '2a3b4c5d6e7f'
down_revision: Union[str, Sequence[str], None] = '1a2b3c4d5e6f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema to add app_reviews table if not exists."""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = inspector.get_table_names()
    
    if 'app_reviews' not in tables:
        op.create_table(
            'app_reviews',
            sa.Column('id', sa.UUID(), nullable=False),
            sa.Column('user_id', sa.UUID(), nullable=False),
            sa.Column('rating', sa.Integer(), nullable=False),
            sa.Column('feedback_text', sa.Text(), nullable=True),
            sa.Column('session_id', sa.UUID(), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(['session_id'], ['sessions.id'], ondelete='SET NULL'),
            sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_app_reviews_id'), 'app_reviews', ['id'], unique=False)
        op.create_index(op.f('ix_app_reviews_user_id'), 'app_reviews', ['user_id'], unique=False)
        op.create_index(op.f('ix_app_reviews_session_id'), 'app_reviews', ['session_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema to drop app_reviews table."""
    op.drop_index(op.f('ix_app_reviews_session_id'), table_name='app_reviews')
    op.drop_index(op.f('ix_app_reviews_user_id'), table_name='app_reviews')
    op.drop_index(op.f('ix_app_reviews_id'), table_name='app_reviews')
    op.drop_table('app_reviews')
