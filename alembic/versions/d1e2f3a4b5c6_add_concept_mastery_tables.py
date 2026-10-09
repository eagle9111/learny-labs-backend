"""add_concept_mastery_tables

Revision ID: d1e2f3a4b5c6
Revises: c1d2e3f4a5b6
Create Date: 2026-10-04 00:30:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'd1e2f3a4b5c6'
down_revision: Union[str, Sequence[str], None] = 'b1c2d3e4f5a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = inspector.get_table_names()

    # 1. concepts table
    if 'concepts' not in existing_tables:
        op.create_table(
            'concepts',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('gen_random_uuid()')),
            sa.Column('name', sa.String(length=150), nullable=False),
            sa.Column('slug', sa.String(length=150), nullable=False),
            sa.Column('subject', sa.String(length=100), nullable=False, server_default='general'),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('difficulty_level', sa.Float(), nullable=False, server_default='0.5'),
            sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.text('now()')),
            sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.text('now()')),
        )
        op.create_index(op.f('ix_concepts_id'), 'concepts', ['id'], unique=False)
        op.create_index(op.f('ix_concepts_slug'), 'concepts', ['slug'], unique=True)
        op.create_index(op.f('ix_concepts_subject'), 'concepts', ['subject'], unique=False)

    # 2. concept_prerequisites table
    if 'concept_prerequisites' not in existing_tables:
        op.create_table(
            'concept_prerequisites',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('gen_random_uuid()')),
            sa.Column('concept_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('concepts.id', ondelete='CASCADE'), nullable=False),
            sa.Column('prerequisite_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('concepts.id', ondelete='CASCADE'), nullable=False),
            sa.Column('weight', sa.Float(), nullable=False, server_default='1.0'),
            sa.UniqueConstraint('concept_id', 'prerequisite_id', name='uq_concept_prerequisite')
        )
        op.create_index(op.f('ix_concept_prerequisites_concept_id'), 'concept_prerequisites', ['concept_id'], unique=False)
        op.create_index(op.f('ix_concept_prerequisites_prerequisite_id'), 'concept_prerequisites', ['prerequisite_id'], unique=False)

    # 3. student_concept_mastery table
    if 'student_concept_mastery' not in existing_tables:
        op.create_table(
            'student_concept_mastery',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('gen_random_uuid()')),
            sa.Column('user_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('concept_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('concepts.id', ondelete='CASCADE'), nullable=False),
            sa.Column('p_mastery', sa.Float(), nullable=False, server_default='0.10'),
            sa.Column('total_attempts', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('correct_attempts', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('streak', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('stability', sa.Float(), nullable=False, server_default='1.0'),
            sa.Column('difficulty', sa.Float(), nullable=False, server_default='5.0'),
            sa.Column('last_attempt_at', sa.DateTime(), nullable=True),
            sa.Column('next_review_due', sa.DateTime(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.text('now()')),
            sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.text('now()')),
            sa.UniqueConstraint('user_id', 'concept_id', name='uq_user_concept_mastery')
        )
        op.create_index(op.f('ix_student_concept_mastery_id'), 'student_concept_mastery', ['id'], unique=False)
        op.create_index(op.f('ix_student_concept_mastery_user_id'), 'student_concept_mastery', ['user_id'], unique=False)
        op.create_index(op.f('ix_student_concept_mastery_concept_id'), 'student_concept_mastery', ['concept_id'], unique=False)
        op.create_index(op.f('ix_student_concept_mastery_next_review_due'), 'student_concept_mastery', ['next_review_due'], unique=False)
        op.create_index('idx_mastery_user_concept', 'student_concept_mastery', ['user_id', 'concept_id'])
        op.create_index('idx_mastery_review_due', 'student_concept_mastery', ['user_id', 'next_review_due'])

    # 4. student_misconceptions table
    if 'student_misconceptions' not in existing_tables:
        op.create_table(
            'student_misconceptions',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('gen_random_uuid()')),
            sa.Column('user_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('session_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('sessions.id', ondelete='SET NULL'), nullable=True),
            sa.Column('concept_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('concepts.id', ondelete='SET NULL'), nullable=True),
            sa.Column('misconception_name', sa.String(length=200), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('context_observed', sa.Text(), nullable=True),
            sa.Column('occurrence_count', sa.Integer(), nullable=False, server_default='1'),
            sa.Column('is_resolved', sa.Boolean(), nullable=False, server_default='false'),
            sa.Column('resolved_at', sa.DateTime(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.text('now()')),
            sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.text('now()')),
        )
        op.create_index(op.f('ix_student_misconceptions_id'), 'student_misconceptions', ['id'], unique=False)
        op.create_index(op.f('ix_student_misconceptions_user_id'), 'student_misconceptions', ['user_id'], unique=False)
        op.create_index(op.f('ix_student_misconceptions_session_id'), 'student_misconceptions', ['session_id'], unique=False)
        op.create_index(op.f('ix_student_misconceptions_concept_id'), 'student_misconceptions', ['concept_id'], unique=False)
        op.create_index('idx_misconception_user_resolved', 'student_misconceptions', ['user_id', 'is_resolved'])


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = inspector.get_table_names()

    if 'student_misconceptions' in existing_tables:
        op.drop_table('student_misconceptions')

    if 'student_concept_mastery' in existing_tables:
        op.drop_table('student_concept_mastery')

    if 'concept_prerequisites' in existing_tables:
        op.drop_table('concept_prerequisites')

    if 'concepts' in existing_tables:
        op.drop_table('concepts')
