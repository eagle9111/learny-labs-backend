"""add_inbox_fields_to_notifications

Revision ID: 0a6d485a4314
Revises: e0f1a2b3c4d5
Create Date: 2026-08-28 14:59:44.738560

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0a6d485a4314'
down_revision: Union[str, Sequence[str], None] = 'e0f1a2b3c4d5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('notifications', sa.Column('recipient_user_id', sa.UUID(), nullable=True))
    op.add_column('notifications', sa.Column('parent_id', sa.UUID(), nullable=True))
    op.add_column('notifications', sa.Column('is_from_admin', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('notifications', sa.Column('is_broadcast', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('notifications', sa.Column('is_deleted_by_admin', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('notifications', sa.Column('is_deleted_by_user', sa.Boolean(), server_default='false', nullable=False))
    op.create_index(op.f('ix_notifications_parent_id'), 'notifications', ['parent_id'], unique=False)
    op.create_index(op.f('ix_notifications_recipient_user_id'), 'notifications', ['recipient_user_id'], unique=False)
    op.create_foreign_key('fk_notifications_recipient_user', 'notifications', 'users', ['recipient_user_id'], ['id'], ondelete='CASCADE')
    op.create_foreign_key('fk_notifications_parent', 'notifications', 'notifications', ['parent_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('fk_notifications_parent', 'notifications', type_='foreignkey')
    op.drop_constraint('fk_notifications_recipient_user', 'notifications', type_='foreignkey')
    op.drop_index(op.f('ix_notifications_recipient_user_id'), table_name='notifications')
    op.drop_index(op.f('ix_notifications_parent_id'), table_name='notifications')
    op.drop_column('notifications', 'is_deleted_by_user')
    op.drop_column('notifications', 'is_deleted_by_admin')
    op.drop_column('notifications', 'is_broadcast')
    op.drop_column('notifications', 'is_from_admin')
    op.drop_column('notifications', 'parent_id')
    op.drop_column('notifications', 'recipient_user_id')
