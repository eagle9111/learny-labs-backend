"""add_user_notification_states

Revision ID: 1a2b3c4d5e6f
Revises: 0a6d485a4314
Create Date: 2026-09-06 21:55:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '1a2b3c4d5e6f'
down_revision: Union[str, Sequence[str], None] = '0a6d485a4314'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema to add user_notification_states table if not exists."""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = inspector.get_table_names()
    
    if 'user_notification_states' not in tables:
        op.create_table(
            'user_notification_states',
            sa.Column('id', sa.UUID(), nullable=False),
            sa.Column('user_id', sa.UUID(), nullable=False),
            sa.Column('notification_id', sa.UUID(), nullable=False),
            sa.Column('is_read', sa.Boolean(), server_default='false', nullable=False),
            sa.Column('is_deleted', sa.Boolean(), server_default='false', nullable=False),
            sa.Column('read_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(['notification_id'], ['notifications.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('user_id', 'notification_id', name='uq_user_notification_state')
        )
        op.create_index(op.f('ix_user_notification_states_id'), 'user_notification_states', ['id'], unique=False)
        op.create_index(op.f('ix_user_notification_states_user_id'), 'user_notification_states', ['user_id'], unique=False)
        op.create_index(op.f('ix_user_notification_states_notification_id'), 'user_notification_states', ['notification_id'], unique=False)
        op.create_index(op.f('ix_user_notification_states_is_read'), 'user_notification_states', ['is_read'], unique=False)
        op.create_index(op.f('ix_user_notification_states_is_deleted'), 'user_notification_states', ['is_deleted'], unique=False)


def downgrade() -> None:
    """Downgrade schema to drop user_notification_states table."""
    op.drop_index(op.f('ix_user_notification_states_is_deleted'), table_name='user_notification_states')
    op.drop_index(op.f('ix_user_notification_states_is_read'), table_name='user_notification_states')
    op.drop_index(op.f('ix_user_notification_states_notification_id'), table_name='user_notification_states')
    op.drop_index(op.f('ix_user_notification_states_user_id'), table_name='user_notification_states')
    op.drop_index(op.f('ix_user_notification_states_id'), table_name='user_notification_states')
    op.drop_table('user_notification_states')
