import json
import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from pydantic import BaseModel
from app.db.connection import get_db
from app.models.session import Session as SessionModel
from app.agent import tutor_prompt_builder
from app.services.agent.classroom_agent_service import classroom_agent_service
from app.agent.tools import get_tutor_agent_tools
from app.core.config import get_settings

router = APIRouter()

class ChatRequest(BaseModel):
    message: str

@router.post("/{session_id}/chat")
async def stream_classroom_chat_interaction(
    session_id: str,
    request: ChatRequest,
    db: Session = Depends(get_db)
):
    """
    HTTP POST streaming SSE endpoint for the classroom AI agent interaction.
    """
    # Verify GEMINI_API_KEY is configured in .env
    settings = get_settings()
    if not settings.GEMINI_API_KEY:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="GEMINI_API_KEY is not set in backend .env file"
        )

    # Fetch session data safely
    try:
        session_uuid = uuid.UUID(session_id)
        db_session = db.query(SessionModel).filter(SessionModel.id == session_uuid).first()
    except Exception as e:
        print(f"Invalid UUID or query error for session_id {session_id}: {e}")
        db_session = None

    if not db_session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found"
        )

    if db_session.time_consumed_minutes >= db_session.max_time_minutes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Session completed"
        )

    from app.models.session_memory import SessionMemory
    from app.services.agent.question_analyzer_service import question_analyzer_service

    # Retrieve or create session memory context
    session_memory = db.query(SessionMemory).filter(SessionMemory.session_id == db_session.id).first()
    if not session_memory:
        session_memory = SessionMemory(
            session_id=db_session.id,
            topics_mastered="Initial introduction to " + (db_session.learning_goal or "subject"),
            topics_pending=db_session.learning_goal or "Core principles",
            summary="New session started."
        )
        db.add(session_memory)
        db.commit()
        db.refresh(session_memory)

    # Retrieve or create question analyzer for this session
    question_analyzer = question_analyzer_service.get_or_create_analyzer(db, db_session)

    # Build context-aware system instruction dynamically using TutorPromptBuilder
    system_instruction = tutor_prompt_builder.build_classroom_prompt(
        session=db_session,
        memory=session_memory,
        analyzer=question_analyzer,
        documents=getattr(db_session, 'documents', None)
    )

    tools = get_tutor_agent_tools()

    # Return StreamingResponse with text/event-stream media type
    return StreamingResponse(
        classroom_agent_service.generate_classroom_stream_response(
            session_id=str(db_session.id),
            prompt=request.message,
            system_instruction=system_instruction,
            tools=tools,
            db=db
        ),
        media_type="text/event-stream"
    )

