"""Add projects table and hierarchy

Revision ID: 9897c588e905
Revises: 9f4b7f9649de
Create Date: 2026-07-30 13:45:29.325300

"""
from typing import Sequence, Union
import uuid
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '9897c588e905'
down_revision: Union[str, Sequence[str], None] = '9f4b7f9649de'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # 1. Create projects table using pre-existing enum types
    op.create_table('projects',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('prior_knowledge', postgresql.ENUM('NONE', 'BEGINNER', 'INTERMEDIATE', 'ADVANCED', name='priorknowledgelevel', create_type=False), nullable=False),
        sa.Column('language', postgresql.ENUM('ENGLISH', 'SPANISH', 'FRENCH', 'GERMAN', 'ARABIC', name='tutorlanguage', create_type=False), nullable=False),
        sa.Column('learning_goal', sa.String(), nullable=True),
        sa.Column('tutor_persona', postgresql.ENUM('ENCOURAGING', 'STRICT', 'SOCRATIC', name='tutorpersona', create_type=False), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_projects_id'), 'projects', ['id'], unique=False)
    op.create_index(op.f('ix_projects_user_id'), 'projects', ['user_id'], unique=False)

    # 2. Add project_id columns to sessions, session_documents, question_analyzers as nullable
    op.add_column('sessions', sa.Column('project_id', sa.UUID(), nullable=True))
    op.create_foreign_key('fk_sessions_projects', 'sessions', 'projects', ['project_id'], ['id'], ondelete='CASCADE')
    op.create_index(op.f('ix_sessions_project_id'), 'sessions', ['project_id'], unique=False)
    op.create_index('idx_sessions_user_created', 'sessions', ['user_id', 'created_at'], unique=False)

    op.add_column('session_documents', sa.Column('project_id', sa.UUID(), nullable=True))
    op.create_foreign_key('fk_session_documents_projects', 'session_documents', 'projects', ['project_id'], ['id'], ondelete='CASCADE')
    op.create_index(op.f('ix_session_documents_project_id'), 'session_documents', ['project_id'], unique=False)
    op.alter_column('session_documents', 'session_id', existing_type=sa.UUID(), nullable=True)

    op.add_column('question_analyzers', sa.Column('project_id', sa.UUID(), nullable=True))
    op.create_foreign_key('fk_question_analyzers_projects', 'question_analyzers', 'projects', ['project_id'], ['id'], ondelete='CASCADE')
    op.create_index(op.f('ix_question_analyzers_project_id'), 'question_analyzers', ['project_id'], unique=True)
    op.create_index('idx_question_analyzer_project_id', 'question_analyzers', ['project_id'], unique=False)

    # 3. Data migration: Migrate existing sessions to projects
    connection = op.get_bind()
    
    sessions = connection.execute(
        sa.text("SELECT id, user_id, name, prior_knowledge, language, learning_goal, tutor_persona, created_at FROM sessions")
    ).fetchall()

    for s in sessions:
        s_id, user_id, name, prior_knowledge, language, learning_goal, tutor_persona, created_at = s
        proj_id = uuid.uuid4()
        
        # Insert a project record
        connection.execute(
            sa.text(
                "INSERT INTO projects (id, user_id, name, prior_knowledge, language, learning_goal, tutor_persona, created_at, updated_at) "
                "VALUES (:id, :user_id, :name, :prior_knowledge, :language, :learning_goal, :tutor_persona, :created_at, :created_at)"
            ),
            {
                "id": proj_id,
                "user_id": user_id,
                "name": f"Folder - {name}",
                "prior_knowledge": prior_knowledge,
                "language": language,
                "learning_goal": learning_goal,
                "tutor_persona": tutor_persona,
                "created_at": created_at
            }
        )

        # Update the session to point to the new project
        connection.execute(
            sa.text("UPDATE sessions SET project_id = :project_id WHERE id = :session_id"),
            {"project_id": proj_id, "session_id": s_id}
        )

        # Update documents linked to this session to set project_id
        connection.execute(
            sa.text("UPDATE session_documents SET project_id = :project_id WHERE session_id = :session_id"),
            {"project_id": proj_id, "session_id": s_id}
        )

        # Update question_analyzer linked to this session to set project_id
        connection.execute(
            sa.text("UPDATE question_analyzers SET project_id = :project_id WHERE session_id = :session_id"),
            {"project_id": proj_id, "session_id": s_id}
        )

    # 4. Now drop the migrated columns from sessions
    op.drop_column('sessions', 'learning_goal')
    op.drop_column('sessions', 'language')
    op.drop_column('sessions', 'prior_knowledge')
    op.drop_column('sessions', 'tutor_persona')


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column('sessions', sa.Column('tutor_persona', postgresql.ENUM('ENCOURAGING', 'STRICT', 'SOCRATIC', name='tutorpersona'), autoincrement=False, nullable=True))
    op.add_column('sessions', sa.Column('prior_knowledge', postgresql.ENUM('NONE', 'BEGINNER', 'INTERMEDIATE', 'ADVANCED', name='priorknowledgelevel'), autoincrement=False, nullable=False, server_default='NONE'))
    op.add_column('sessions', sa.Column('language', postgresql.ENUM('ENGLISH', 'SPANISH', 'FRENCH', 'GERMAN', 'ARABIC', name='tutorlanguage'), autoincrement=False, nullable=False, server_default='ENGLISH'))
    op.add_column('sessions', sa.Column('learning_goal', sa.VARCHAR(), autoincrement=False, nullable=True))
    
    op.drop_constraint('fk_sessions_projects', 'sessions', type_='foreignkey')
    op.drop_index(op.f('ix_sessions_project_id'), table_name='sessions')
    op.drop_index('idx_sessions_user_created', table_name='sessions')
    op.drop_column('sessions', 'project_id')
    
    op.drop_constraint('fk_session_documents_projects', 'session_documents', type_='foreignkey')
    op.drop_index(op.f('ix_session_documents_project_id'), table_name='session_documents')
    op.alter_column('session_documents', 'session_id', existing_type=sa.UUID(), nullable=False)
    op.drop_column('session_documents', 'project_id')
    
    op.drop_constraint('fk_question_analyzers_projects', 'question_analyzers', type_='foreignkey')
    op.drop_index(op.f('ix_question_analyzers_project_id'), table_name='question_analyzers')
    op.drop_index('idx_question_analyzer_project_id', table_name='question_analyzers')
    op.drop_column('question_analyzers', 'project_id')
    
    op.drop_index(op.f('ix_projects_user_id'), table_name='projects')
    op.drop_index(op.f('ix_projects_id'), table_name='projects')
    op.drop_table('projects')
