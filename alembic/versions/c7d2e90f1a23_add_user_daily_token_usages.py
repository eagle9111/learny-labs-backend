"""add_user_daily_token_usages

Revision ID: c7d2e90f1a23
Revises: 084b68029a03
Create Date: 2026-08-08 14:56:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'c7d2e90f1a23'
down_revision: Union[str, Sequence[str], None] = '5c6034da8567'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'user_daily_token_usages',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('date', sa.Date(), nullable=False),
        sa.Column('input_tokens', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('output_tokens', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('used_tokens', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('daily_budget', sa.Integer(), nullable=False, server_default='50000'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('NOW()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('NOW()')),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'date', name='uix_user_daily_tokens_user_date')
    )
    op.create_index(op.f('ix_user_daily_token_usages_id'), 'user_daily_token_usages', ['id'], unique=False)
    op.create_index(op.f('ix_user_daily_token_usages_user_id'), 'user_daily_token_usages', ['user_id'], unique=False)
    op.create_index(op.f('ix_user_daily_token_usages_date'), 'user_daily_token_usages', ['date'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_user_daily_token_usages_date'), table_name='user_daily_token_usages')
    op.drop_index(op.f('ix_user_daily_token_usages_user_id'), table_name='user_daily_token_usages')
    op.drop_index(op.f('ix_user_daily_token_usages_id'), table_name='user_daily_token_usages')
    op.drop_table('user_daily_token_usages')
