"""add board status and history table

Revision ID: b5d4e3f2a109
Revises: 084b68029a03
Create Date: 2026-08-02 11:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'b5d4e3f2a109'
down_revision: Union[str, Sequence[str], None] = '4d8e92a10b12'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None



def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = inspector.get_table_names()

    if 'active_board_items' not in tables:
        op.create_table(
            'active_board_items',
            sa.Column('id', sa.UUID(), nullable=False),
            sa.Column('session_id', sa.UUID(), nullable=False),
            sa.Column('content_type', sa.String(), nullable=False),
            sa.Column('content', sa.String(), nullable=False),
            sa.Column('priority', sa.String(), server_default='medium', nullable=True),
            sa.Column('width', sa.String(), nullable=True),
            sa.Column('height', sa.String(), nullable=True),
            sa.Column('status', sa.String(), server_default='visible', nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
            sa.ForeignKeyConstraint(['session_id'], ['sessions.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_active_board_items_id'), 'active_board_items', ['id'], unique=False)
        op.create_index(op.f('ix_active_board_items_session_id'), 'active_board_items', ['session_id'], unique=False)
        op.create_index(op.f('ix_active_board_items_status'), 'active_board_items', ['status'], unique=False)
    else:
        columns = [c['name'] for c in inspector.get_columns('active_board_items')]
        if 'status' not in columns:
            op.add_column('active_board_items', sa.Column('status', sa.String(), server_default='visible', nullable=False))
            op.create_index(op.f('ix_active_board_items_status'), 'active_board_items', ['status'], unique=False)

    if 'session_board_histories' not in tables:
        op.create_table(
            'session_board_histories',
            sa.Column('id', sa.UUID(), nullable=False),
            sa.Column('session_id', sa.UUID(), nullable=False),
            sa.Column('item_id', sa.String(), nullable=True),
            sa.Column('action', sa.String(), nullable=False),
            sa.Column('content_type', sa.String(), nullable=False),
            sa.Column('content', sa.Text(), nullable=False),
            sa.Column('previous_content', sa.Text(), nullable=True),
            sa.Column('status_before', sa.String(), nullable=True),
            sa.Column('status_after', sa.String(), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.ForeignKeyConstraint(['session_id'], ['sessions.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_session_board_histories_id'), 'session_board_histories', ['id'], unique=False)
        op.create_index(op.f('ix_session_board_histories_session_id'), 'session_board_histories', ['session_id'], unique=False)
        op.create_index(op.f('ix_session_board_histories_item_id'), 'session_board_histories', ['item_id'], unique=False)
        op.create_index(op.f('ix_session_board_histories_created_at'), 'session_board_histories', ['created_at'], unique=False)
        op.create_index('idx_session_board_history_lookup', 'session_board_histories', ['session_id', 'created_at'], unique=False)


def downgrade() -> None:
    op.drop_index('idx_session_board_history_lookup', table_name='session_board_histories')
    op.drop_index(op.f('ix_session_board_histories_created_at'), table_name='session_board_histories')
    op.drop_index(op.f('ix_session_board_histories_item_id'), table_name='session_board_histories')
    op.drop_index(op.f('ix_session_board_histories_session_id'), table_name='session_board_histories')
    op.drop_index(op.f('ix_session_board_histories_id'), table_name='session_board_histories')
    op.drop_table('session_board_histories')
    op.drop_index(op.f('ix_active_board_items_status'), table_name='active_board_items')
    op.drop_column('active_board_items', 'status')
