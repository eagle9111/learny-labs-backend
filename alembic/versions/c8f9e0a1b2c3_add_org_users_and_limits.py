"""add_org_users_and_limits

Revision ID: c8f9e0a1b2c3
Revises: b7e8a9c0d1e2
Create Date: 2026-08-27 12:15:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'c8f9e0a1b2c3'
down_revision: Union[str, Sequence[str], None] = 'b7e8a9c0d1e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add max_students to organizations table
    op.add_column('organizations', sa.Column('max_students', sa.Integer(), server_default='50', nullable=False))
    
    # Add organization_id and role to users table
    op.add_column('users', sa.Column('organization_id', postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column('users', sa.Column('role', sa.String(), server_default='student', nullable=False))
    
    op.create_index('idx_users_organization_id', 'users', ['organization_id'])
    op.create_foreign_key(
        'fk_users_organization_id_organizations',
        'users',
        'organizations',
        ['organization_id'],
        ['id'],
        ondelete='SET NULL'
    )


def downgrade() -> None:
    op.drop_constraint('fk_users_organization_id_organizations', 'users', type_='foreignkey')
    op.drop_index('idx_users_organization_id', table_name='users')
    op.drop_column('users', 'role')
    op.drop_column('users', 'organization_id')
    op.drop_column('organizations', 'max_students')
