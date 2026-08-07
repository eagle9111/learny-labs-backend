from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.db.connection import get_db
from app.security.dependencies import get_current_user
from app.models.user import User
from app.models.user_learning_profile import UserLearningProfile
from app.schemas.user_learning_profile_schema import UserLearningProfileResponse, UserLearningProfileUpdate
from app.common.enums import LearningStyle, PreferredPace

router = APIRouter(tags=["learning-profile"])

@router.get("/options")
async def get_learning_profile_options():
    return {
        "learning_style": [{"value": e.value, "label": e.name.replace("_", " ").title()} for e in LearningStyle],
        "preferred_pace": [{"value": e.value, "label": e.name.replace("_", " ").title()} for e in PreferredPace],
    }

@router.get("", response_model=UserLearningProfileResponse)
async def get_user_learning_profile(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Get the User Learning Profile for the current user.
    """
    result = await db.execute(select(UserLearningProfile).filter(UserLearningProfile.user_id == current_user.id))
    profile = result.scalars().first()

    if not profile:
        # Create default if missing
        profile = UserLearningProfile(user_id=current_user.id)
        db.add(profile)
        await db.commit()
        await db.refresh(profile)

    return profile

@router.put("", response_model=UserLearningProfileResponse)
async def update_user_learning_profile(
    update_data: UserLearningProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(UserLearningProfile).filter(UserLearningProfile.user_id == current_user.id))
    profile = result.scalars().first()

    if not profile:
        profile = UserLearningProfile(user_id=current_user.id)
        db.add(profile)

    for field, value in update_data.model_dump(exclude_unset=True).items():
        setattr(profile, field, value)

    await db.commit()
    await db.refresh(profile)
    return profile
