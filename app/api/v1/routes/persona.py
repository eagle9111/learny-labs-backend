from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.db.connection import get_db
from app.security.dependencies import get_current_user
from app.models.user import User
from app.models.user_persona_profile import UserPersonaProfile
from app.schemas.user_persona_schema import UserPersonaProfileResponse, UserPersonaProfileUpdate
from app.common.enums import (
    FrustrationTolerance,
    AttentionSpan,
    MotivationLevel,
    FeedbackStyle,
    CommunicationStyle,
)

router = APIRouter(tags=["persona"])

@router.get("/options")
async def get_persona_options():
    return {
        "frustration_tolerance": [{"value": e.value, "label": e.name.replace("_", " ").title()} for e in FrustrationTolerance],
        "attention_span": [{"value": e.value, "label": e.name.replace("_", " ").title()} for e in AttentionSpan],
        "motivation_level": [{"value": e.value, "label": e.name.replace("_", " ").title()} for e in MotivationLevel],
        "feedback_style": [{"value": e.value, "label": e.name.replace("_", " ").title()} for e in FeedbackStyle],
        "communication_style": [{"value": e.value, "label": e.name.replace("_", " ").title()} for e in CommunicationStyle],
    }

@router.get("", response_model=UserPersonaProfileResponse)
async def get_user_persona_profile(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Get the AI-generated User Persona Profile for the current user.
    """
    result = await db.execute(select(UserPersonaProfile).filter(UserPersonaProfile.user_id == current_user.id))
    persona = result.scalars().first()

    if not persona:
        # Create default if missing
        persona = UserPersonaProfile(user_id=current_user.id)
        db.add(persona)
        await db.commit()
        await db.refresh(persona)

    return persona

@router.put("", response_model=UserPersonaProfileResponse)
async def update_user_persona_profile(
    update_data: UserPersonaProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(UserPersonaProfile).filter(UserPersonaProfile.user_id == current_user.id))
    persona = result.scalars().first()

    if not persona:
        persona = UserPersonaProfile(user_id=current_user.id)
        db.add(persona)

    for field, value in update_data.model_dump(exclude_unset=True).items():
        setattr(persona, field, value)

    await db.commit()
    await db.refresh(persona)
    return persona
