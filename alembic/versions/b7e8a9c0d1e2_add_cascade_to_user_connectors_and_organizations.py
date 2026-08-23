"""add_cascade_to_user_connectors_and_organizations

Revision ID: b7e8a9c0d1e2
Revises: 57091f9421a8
Create Date: 2026-08-23 14:46:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7e8a9c0d1e2'
down_revision: Union[str, Sequence[str], None] = '57091f9421a8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Drop existing foreign key constraints
    op.drop_constraint('user_connectors_user_id_fkey', 'user_connectors', type_='foreignkey')
    op.drop_constraint('organizations_user_id_fkey', 'organizations', type_='foreignkey')

    # Recreate with ON DELETE CASCADE
    op.create_foreign_key(
        'user_connectors_user_id_fkey',
        'user_connectors',
        'users',
        ['user_id'],
        ['id'],
        ondelete='CASCADE'
    )
    op.create_foreign_key(
        'organizations_user_id_fkey',
        'organizations',
        'users',
        ['user_id'],
        ['id'],
        ondelete='CASCADE'
    )


def downgrade() -> None:
    op.drop_constraint('organizations_user_id_fkey', 'organizations', type_='foreignkey')
    op.drop_constraint('user_connectors_user_id_fkey', 'user_connectors', type_='foreignkey')

    op.create_foreign_key(
        'user_connectors_user_id_fkey',
        'user_connectors',
        'users',
        ['user_id'],
        ['id']
    )
    op.create_foreign_key(
        'organizations_user_id_fkey',
        'organizations',
        'users',
        ['user_id'],
        ['id']
    )
