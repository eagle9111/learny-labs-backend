import json
import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from pydantic import BaseModel, Field
from app.db.connection import get_db
from app.models.session import Session as SessionModel
from app.models.user import User
from app.security.dependencies import get_current_user
from app.agent import tutor_prompt_builder
from app.services.agent.classroom_agent_service import classroom_agent_service
from app.agent.tools import get_tutor_agent_tools
from app.core.config import get_settings

router = APIRouter()

from typing import Optional
class ChatRequest(BaseModel):
    message: str = Field(..., max_length=500, description="The user prompt with length limit for cost control")
    gender: Optional[str] = "MALE"

@router.post("/{session_id}/chat")
async def stream_classroom_chat_interaction(
    session_id: str,
    request: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    settings = get_settings()
    if not settings.GEMINI_API_KEY:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="GEMINI_API_KEY is not set in backend .env file"
        )

    try:
        session_uuid = uuid.UUID(session_id)
        result = await db.execute(
            select(SessionModel)
            .options(
                selectinload(SessionModel.project),
                selectinload(SessionModel.board_notes)
            )
            .filter(SessionModel.id == session_uuid)
        )
        db_session = result.scalars().first()
    except Exception as e:
        print(f"Invalid UUID or query error for session_id {session_id}: {e}")
        db_session = None

    if not db_session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found"
        )

    if db_session.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to access this session"
        )

    if db_session.time_consumed_minutes >= db_session.max_time_minutes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Session completed"
        )

    from app.models.session_memory import SessionMemory

    result_mem = await db.execute(select(SessionMemory).filter(SessionMemory.session_id == db_session.id))
    session_memory = result_mem.scalars().first()
    if not session_memory:
        from app.models.project import Project
        if db_session.project_id:
             result_proj = await db.execute(select(Project).filter(Project.id == db_session.project_id))
             project = result_proj.scalars().first()
             goal = project.learning_goal if project else None
        else:
             project = None
             goal = None

        session_memory = SessionMemory(
            session_id=db_session.id,
            topics_mastered="Initial introduction to " + (goal or "subject"),
            topics_pending=goal or "Core principles",
            summary="New session started."
        )
        db.add(session_memory)
        await db.commit()
        await db.refresh(session_memory)

    documents = None
    if db_session.project_id:
        from app.models.project_document import ProjectDocument
        result_docs = await db.execute(select(ProjectDocument).filter(ProjectDocument.project_id == db_session.project_id))
        documents = result_docs.scalars().all()

    # FORCE a complete refresh of the db_session with eager loaded relationships right before building prompt.
    # This prevents ANY MissingGreenlet errors regardless of commits or expired identity maps.
    refreshed_session = await db.scalar(
        select(SessionModel)
        .options(
            selectinload(SessionModel.project),
            selectinload(SessionModel.board_notes)
        )
        .filter(SessionModel.id == db_session.id)
        .execution_options(populate_existing=True)
    )
    if refreshed_session:
        db_session = refreshed_session

    system_instruction = tutor_prompt_builder.build_classroom_prompt(
        session=db_session,
        memory=session_memory,
        documents=documents
    )

    tools = get_tutor_agent_tools()

    return StreamingResponse(
        classroom_agent_service.generate_classroom_stream_response(
            session_id=str(db_session.id),
            prompt=request.message,
            system_instruction=system_instruction,
            tools=tools,
            db=None,
            gender=request.gender or "MALE"
        ),
        media_type="text/event-stream"
    )

@router.post("/{session_id}/idle_ping")
async def trigger_proactive_idle_ping(
    session_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    settings = get_settings()
    if not settings.GEMINI_API_KEY:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="GEMINI_API_KEY is not set in backend .env file"
        )

    try:
        session_uuid = uuid.UUID(session_id)
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid session_id format")

    result = await db.execute(
        select(SessionModel)
        .options(
            selectinload(SessionModel.project),
            selectinload(SessionModel.board_notes)
        )
        .filter(SessionModel.id == session_uuid)
    )
    db_session = result.scalars().first()
    
    if not db_session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    if db_session.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to access this session")

    if db_session.time_consumed_minutes >= db_session.max_time_minutes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Session completed")

    from app.models.session_memory import SessionMemory
    result_mem = await db.execute(select(SessionMemory).filter(SessionMemory.session_id == db_session.id))
    session_memory = result_mem.scalars().first()
    
    documents = None
    if db_session.project_id:
        from app.models.project_document import ProjectDocument
        result_docs = await db.execute(select(ProjectDocument).filter(ProjectDocument.project_id == db_session.project_id))
        documents = result_docs.scalars().all()
    
    # FORCE a complete refresh of the db_session with eager loaded relationships right before building prompt.
    refreshed_session = await db.scalar(
        select(SessionModel)
        .options(
            selectinload(SessionModel.project),
            selectinload(SessionModel.board_notes)
        )
        .filter(SessionModel.id == session_uuid)
        .execution_options(populate_existing=True)
    )
    if refreshed_session:
        db_session = refreshed_session

    system_instruction = tutor_prompt_builder.build_classroom_prompt(
        session=db_session,
        memory=session_memory,
        documents=documents
    )

    prompt = "[SYSTEM EVENT: The user has been completely silent and idle for a while. Proactively check on them as a warm, human teacher. Ask if they are still there, if they understand, or if they need you to clarify anything. Be brief and engaging.]"

    tools = get_tutor_agent_tools()

    return StreamingResponse(
        classroom_agent_service.generate_classroom_stream_response(
            session_id=str(db_session.id),
            prompt=prompt,
            system_instruction=system_instruction,
            tools=tools,
            db=None,
            gender="MALE"
        ),
        media_type="text/event-stream"
    )

