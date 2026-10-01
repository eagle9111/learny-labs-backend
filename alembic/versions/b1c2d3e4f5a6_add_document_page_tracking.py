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
    op.execute("ALTER TABLE session_memories ADD COLUMN IF NOT EXISTS current_document_id UUID;")
    op.execute("ALTER TABLE session_memories ADD COLUMN IF NOT EXISTS current_page INTEGER DEFAULT 1;")
    op.execute("ALTER TABLE project_documents ADD COLUMN IF NOT EXISTS last_page_read INTEGER DEFAULT 1;")


def downgrade() -> None:
    """Remove document page tracking columns."""
    op.execute("ALTER TABLE project_documents DROP COLUMN IF EXISTS last_page_read;")
    op.execute("ALTER TABLE session_memories DROP COLUMN IF EXISTS current_page;")
    op.execute("ALTER TABLE session_memories DROP COLUMN IF EXISTS current_document_id;")
