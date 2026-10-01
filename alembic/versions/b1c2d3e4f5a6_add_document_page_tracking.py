"""add_document_page_tracking

Revision ID: b1c2d3e4f5a6
Revises: a4b5c6d7e8f9
Create Date: 2026-10-01 21:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'b1c2d3e4f5a6'
down_revision: Union[str, Sequence[str], None] = 'a4b5c6d7e8f9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add document page tracking columns to session_memories and project_documents."""
    op.add_column('session_memories', sa.Column('current_document_id', postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column('session_memories', sa.Column('current_page', sa.Integer(), nullable=True, server_default='1'))
    op.add_column('project_documents', sa.Column('last_page_read', sa.Integer(), nullable=True, server_default='1'))


def downgrade() -> None:
    """Remove document page tracking columns."""
    op.drop_column('project_documents', 'last_page_read')
    op.drop_column('session_memories', 'current_page')
    op.drop_column('session_memories', 'current_document_id')
