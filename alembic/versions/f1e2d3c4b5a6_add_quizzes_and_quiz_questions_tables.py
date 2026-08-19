"""add quizzes and quiz questions tables

Revision ID: f1e2d3c4b5a6
Revises: e7b8c9d0f1a2
Create Date: 2026-08-19 20:30:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'f1e2d3c4b5a6'
down_revision: Union[str, Sequence[str], None] = 'e7b8c9d0f1a2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == 'postgresql'

    if is_postgres:
        quiz_difficulty_enum = postgresql.ENUM('easy', 'medium', 'hard', 'hardcore', name='quizdifficulty', create_type=False)
        quiz_status_enum = postgresql.ENUM('pending', 'generating', 'ready', 'failed', name='quizstatus', create_type=False)
        
        # Create enums if they do not exist
        op.execute("DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'quizdifficulty') THEN CREATE TYPE quizdifficulty AS ENUM ('easy', 'medium', 'hard', 'hardcore'); END IF; END $$;")
        op.execute("DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'quizstatus') THEN CREATE TYPE quizstatus AS ENUM ('pending', 'generating', 'ready', 'failed'); END IF; END $$;")
    else:
        quiz_difficulty_enum = sa.Enum('easy', 'medium', 'hard', 'hardcore', name='quizdifficulty')
        quiz_status_enum = sa.Enum('pending', 'generating', 'ready', 'failed', name='quizstatus')

    # Create quizzes table
    op.create_table(
        'quizzes',
        sa.Column('id', sa.UUID(as_uuid=True), primary_key=True),
        sa.Column('project_id', sa.UUID(as_uuid=True), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', sa.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('title', sa.String(), nullable=False),
        sa.Column('prompt', sa.Text(), nullable=False),
        sa.Column('difficulty', quiz_difficulty_enum, nullable=False, server_default='medium'),
        sa.Column('curriculum', sa.String(), nullable=True),
        sa.Column('language', sa.String(), nullable=True),
        sa.Column('grade_level', sa.String(), nullable=True),
        sa.Column('max_questions', sa.Integer(), nullable=False, server_default='10'),
        sa.Column('status', quiz_status_enum, nullable=False, server_default='ready'),
        sa.Column('context_session_id', sa.UUID(as_uuid=True), sa.ForeignKey('sessions.id', ondelete='SET NULL'), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now(), onupdate=sa.func.now()),
    )
    op.create_index('ix_quizzes_id', 'quizzes', ['id'], unique=False)
    op.create_index('ix_quizzes_project_id', 'quizzes', ['project_id'], unique=False)
    op.create_index('ix_quizzes_user_id', 'quizzes', ['user_id'], unique=False)
    op.create_index('ix_quizzes_context_session_id', 'quizzes', ['context_session_id'], unique=False)

    # Create quiz_questions table
    op.create_table(
        'quiz_questions',
        sa.Column('id', sa.UUID(as_uuid=True), primary_key=True),
        sa.Column('quiz_id', sa.UUID(as_uuid=True), sa.ForeignKey('quizzes.id', ondelete='CASCADE'), nullable=False),
        sa.Column('question_order', sa.Integer(), nullable=False),
        sa.Column('question_text', sa.Text(), nullable=False),
        sa.Column('options', sa.JSON(), nullable=False),
        sa.Column('correct_option_id', sa.String(), nullable=False),
        sa.Column('explanation', sa.Text(), nullable=False),
        sa.Column('difficulty', sa.String(), nullable=True),
        sa.Column('topic', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_quiz_questions_id', 'quiz_questions', ['id'], unique=False)
    op.create_index('ix_quiz_questions_quiz_id', 'quiz_questions', ['quiz_id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_quiz_questions_quiz_id', table_name='quiz_questions')
    op.drop_index('ix_quiz_questions_id', table_name='quiz_questions')
    op.drop_table('quiz_questions')

    op.drop_index('ix_quizzes_context_session_id', table_name='quizzes')
    op.drop_index('ix_quizzes_user_id', table_name='quizzes')
    op.drop_index('ix_quizzes_project_id', table_name='quizzes')
    op.drop_index('ix_quizzes_id', table_name='quizzes')
    op.drop_table('quizzes')

    bind = op.get_bind()
    if bind.dialect.name == 'postgresql':
        postgresql.ENUM(name='quizstatus').drop(bind, checkfirst=True)
        postgresql.ENUM(name='quizdifficulty').drop(bind, checkfirst=True)
