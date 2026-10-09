"""add promo codes and redemptions

Revision ID: f1a2b3c4d5e6
Revises: e1f2a3b4c5d6
Create Date: 2026-10-04 13:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'f1a2b3c4d5e6'
down_revision: Union[str, None] = 'e1f2a3b4c5d6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = inspector.get_table_names()

    if 'promo_codes' not in existing_tables:
        op.create_table(
            'promo_codes',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column('code', sa.String(length=10), nullable=False),
            sa.Column('credits', sa.Integer(), nullable=False),
            sa.Column('max_redemptions', sa.Integer(), nullable=False),
            sa.Column('redemption_count', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.CheckConstraint('credits >= 1 AND credits <= 100', name='ck_promo_codes_credits_range'),
            sa.CheckConstraint('max_redemptions >= 1', name='ck_promo_codes_max_redemptions_positive'),
        )
        op.create_index('ix_promo_codes_code', 'promo_codes', ['code'], unique=True)
        op.create_index('ix_promo_codes_id', 'promo_codes', ['id'], unique=False)

    if 'promo_code_redemptions' not in existing_tables:
        op.create_table(
            'promo_code_redemptions',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column('promo_code_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('promo_codes.id', ondelete='CASCADE'), nullable=False),
            sa.Column('user_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('credits', sa.Integer(), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint('promo_code_id', 'user_id', name='uq_promo_redemption_code_user'),
        )
        op.create_index('ix_promo_code_redemptions_id', 'promo_code_redemptions', ['id'], unique=False)
        op.create_index('ix_promo_code_redemptions_promo_code_id', 'promo_code_redemptions', ['promo_code_id'], unique=False)
        op.create_index('ix_promo_code_redemptions_user_id', 'promo_code_redemptions', ['user_id'], unique=False)


def downgrade() -> None:
    op.drop_table('promo_code_redemptions')
    op.drop_table('promo_codes')
