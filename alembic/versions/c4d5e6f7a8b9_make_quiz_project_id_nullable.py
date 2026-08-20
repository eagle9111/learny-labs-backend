"""make quiz project_id nullable and set ondelete set null

Revision ID: c4d5e6f7a8b9
Revises: b3c4d5e6f7a8
Create Date: 2026-08-20 09:40:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c4d5e6f7a8b9'
down_revision: Union[str, Sequence[str], None] = 'b3c4d5e6f7a8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == 'postgresql'

    if is_postgres:
        # Drop old foreign key constraint if exists
        op.execute("ALTER TABLE quizzes DROP CONSTRAINT IF EXISTS quizzes_project_id_fkey;")
        op.alter_column('quizzes', 'project_id',
                        existing_type=sa.UUID(),
                        nullable=True)
        # Re-add foreign key with ON DELETE SET NULL
        op.create_foreign_key(
            'quizzes_project_id_fkey',
            'quizzes',
            'projects',
            ['project_id'],
            ['id'],
            ondelete='SET NULL'
        )
    else:
        op.alter_column('quizzes', 'project_id',
                        existing_type=sa.UUID(),
                        nullable=True)


def downgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == 'postgresql'

    if is_postgres:
        op.execute("ALTER TABLE quizzes DROP CONSTRAINT IF EXISTS quizzes_project_id_fkey;")
        op.alter_column('quizzes', 'project_id',
                        existing_type=sa.UUID(),
                        nullable=False)
        op.create_foreign_key(
            'quizzes_project_id_fkey',
            'quizzes',
            'projects',
            ['project_id'],
            ['id'],
            ondelete='CASCADE'
        )
    else:
        op.alter_column('quizzes', 'project_id',
                        existing_type=sa.UUID(),
                        nullable=False)
