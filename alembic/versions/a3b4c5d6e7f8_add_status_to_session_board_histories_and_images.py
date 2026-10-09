"""add status to session board histories and images

Revision ID: a3b4c5d6e7f8
Revises: f1a2b3c4d5e6
Create Date: 2026-10-08 15:10:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'a3b4c5d6e7f8'
down_revision: Union[str, None] = 'f1a2b3c4d5e6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    
    # 1. Update session_board_histories
    if 'session_board_histories' in inspector.get_table_names():
        columns = [c['name'] for c in inspector.get_columns('session_board_histories')]
        if 'status' not in columns:
            op.add_column('session_board_histories', sa.Column('status', sa.String(), server_default='success', nullable=False))
            op.create_index(op.f('ix_session_board_histories_status'), 'session_board_histories', ['status'], unique=False)

    # 2. Update session_images
    if 'session_images' in inspector.get_table_names():
        columns = [c['name'] for c in inspector.get_columns('session_images')]
        if 'status' not in columns:
            op.add_column('session_images', sa.Column('status', sa.String(), server_default='success', nullable=False))
            op.create_index(op.f('ix_session_images_status'), 'session_images', ['status'], unique=False)


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)

    if 'session_images' in inspector.get_table_names():
        columns = [c['name'] for c in inspector.get_columns('session_images')]
        if 'status' in columns:
            op.drop_index(op.f('ix_session_images_status'), table_name='session_images')
            op.drop_column('session_images', 'status')

    if 'session_board_histories' in inspector.get_table_names():
        columns = [c['name'] for c in inspector.get_columns('session_board_histories')]
        if 'status' in columns:
            op.drop_index(op.f('ix_session_board_histories_status'), table_name='session_board_histories')
            op.drop_column('session_board_histories', 'status')
