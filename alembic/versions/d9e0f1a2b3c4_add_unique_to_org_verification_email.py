"""add_unique_to_org_verification_email

Revision ID: d9e0f1a2b3c4
Revises: c8f9e0a1b2c3
Create Date: 2026-08-27 12:37:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = 'd9e0f1a2b3c4'
down_revision: Union[str, Sequence[str], None] = 'c8f9e0a1b2c3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index('ix_organizations_verification_email', 'organizations', ['verification_email'], unique=True)


def downgrade() -> None:
    op.drop_index('ix_organizations_verification_email', table_name='organizations')
