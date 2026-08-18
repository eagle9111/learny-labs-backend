"""add curriculum_documents table for RAG storage

Revision ID: a1b2c3d4e5f6
Revises: f9b8c7d6e5a4
Create Date: 2026-08-13 14:33:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = 'a1b2c3d4e5f6'
down_revision = 'f9b8c7d6e5a4'
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.create_table(
        'curriculum_documents',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column('subject', sa.String(length=100), nullable=False),
        sa.Column('grade_level', sa.String(length=50), nullable=True),
        sa.Column('curriculum', sa.String(length=100), nullable=True),
        sa.Column('country', sa.String(length=50), nullable=True),
        sa.Column('topic', sa.String(length=200), nullable=True),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('metadata_json', postgresql.JSON(astext_type=sa.Text()), nullable=True),
        sa.Column('embedding', postgresql.JSON(astext_type=sa.Text()), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False)
    )

    op.create_index(op.f('ix_curriculum_documents_id'), 'curriculum_documents', ['id'], unique=False)
    op.create_index(op.f('ix_curriculum_documents_subject'), 'curriculum_documents', ['subject'], unique=False)
    op.create_index(op.f('ix_curriculum_documents_grade_level'), 'curriculum_documents', ['grade_level'], unique=False)
    op.create_index(op.f('ix_curriculum_documents_curriculum'), 'curriculum_documents', ['curriculum'], unique=False)
    op.create_index(op.f('ix_curriculum_documents_country'), 'curriculum_documents', ['country'], unique=False)
    op.create_index(op.f('ix_curriculum_documents_topic'), 'curriculum_documents', ['topic'], unique=False)

def downgrade() -> None:
    op.drop_index(op.f('ix_curriculum_documents_topic'), table_name='curriculum_documents')
    op.drop_index(op.f('ix_curriculum_documents_country'), table_name='curriculum_documents')
    op.drop_index(op.f('ix_curriculum_documents_curriculum'), table_name='curriculum_documents')
    op.drop_index(op.f('ix_curriculum_documents_grade_level'), table_name='curriculum_documents')
    op.drop_index(op.f('ix_curriculum_documents_subject'), table_name='curriculum_documents')
    op.drop_index(op.f('ix_curriculum_documents_id'), table_name='curriculum_documents')
    op.drop_table('curriculum_documents')
