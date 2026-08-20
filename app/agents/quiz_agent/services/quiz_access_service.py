import logging
from typing import List, Optional
from uuid import UUID
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.models.project import Project
from app.models.session import Session as SessionModel
from app.models.project_document import ProjectDocument
from app.models.quiz import ProjectQuiz

logger = logging.getLogger(__name__)


class QuizAccessService:
    """
    Centralized access control and authorization verification for quiz operations.
    Ensures safe, parameterized SQL execution with zero SQL injection risk.
    """

    @staticmethod
    async def verify_project_access(db: AsyncSession, project_id: UUID, user_id: UUID) -> Project:
        """
        Verifies project existence and user authorization.
        Raises 404 if project is missing or not owned by the user.
        """
        stmt = select(Project).filter(Project.id == project_id, Project.user_id == user_id)
        result = await db.execute(stmt)
        project = result.scalars().first()
        if not project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Project not found",
            )
        return project

    @staticmethod
    async def verify_session_access(
        db: AsyncSession,
        session_id: UUID,
        project_id: UUID,
        user_id: UUID,
    ) -> SessionModel:
        """
        Verifies that a grounding session belongs to the user.
        """
        stmt = select(SessionModel).filter(
            SessionModel.id == session_id,
            SessionModel.user_id == user_id,
        )
        result = await db.execute(stmt)
        session = result.scalars().first()
        if not session:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Specified session {session_id} not found or access denied",
            )
        return session

    @staticmethod
    async def verify_documents_access(
        db: AsyncSession,
        document_ids: List[UUID],
        project_id: UUID,
    ) -> List[ProjectDocument]:
        """
        Verifies that all specified document IDs belong to the project.
        """
        if not document_ids:
            return []
        stmt = select(ProjectDocument).filter(
            ProjectDocument.id.in_(document_ids),
            ProjectDocument.project_id == project_id,
        )
        result = await db.execute(stmt)
        docs = list(result.scalars().all())
        if len(docs) != len(document_ids):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="One or more specified documents do not belong to this project",
            )
        return docs

    @staticmethod
    async def get_user_quiz(
        db: AsyncSession,
        quiz_id: UUID,
        user_id: UUID,
        with_questions: bool = True,
    ) -> ProjectQuiz:
        """
        Retrieves a quiz owned by the user, optionally eagerly loading questions.
        """
        from sqlalchemy.orm import selectinload

        stmt = select(ProjectQuiz).filter(
            ProjectQuiz.id == quiz_id,
            ProjectQuiz.user_id == user_id,
        )
        if with_questions:
            stmt = stmt.options(selectinload(ProjectQuiz.questions))

        result = await db.execute(stmt)
        quiz = result.scalars().first()
        if not quiz:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Quiz not found",
            )
        return quiz
