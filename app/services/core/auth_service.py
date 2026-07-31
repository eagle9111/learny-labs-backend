from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from fastapi import HTTPException
from google.oauth2 import id_token
from google.auth.transport import requests
from app.core.config import get_settings
from app.security.jwt_handler import create_access_token, create_refresh_token, verify_token
from app.models.user import User
from app.models.user_connector import UserConnector
from app.common.enums import Provider

settings = get_settings()

async def authenticate_google_user(token: str, db: AsyncSession):
    try:
        # Verify Google token
        idinfo = id_token.verify_oauth2_token(
            token, requests.Request(), settings.GOOGLE_CLIENT_ID
        )

        email = idinfo.get("email")
        google_id = idinfo.get("sub")
        full_name = idinfo.get("name")
        pic = idinfo.get("picture")

        if not email or not google_id:
            raise HTTPException(status_code=400, detail="Invalid Google token payload")

        # Check if connector exists
        result = await db.execute(
            select(UserConnector).filter(
                UserConnector.provider == Provider.GOOGLE,
                UserConnector.provider_id == google_id
            )
        )
        connector = result.scalars().first()

        if connector:
            result_user = await db.execute(select(User).filter(User.id == connector.user_id))
            user = result_user.scalars().first()
            if not user:
                raise HTTPException(status_code=404, detail="User associated with this account no longer exists")
        else:
            # Check if user exists by email (if they logged in another way before)
            result = await db.execute(select(User).filter(User.email == email))
            user = result.scalars().first()
            if not user:
                # Create new user
                user = User(
                    email=email,
                    full_name=full_name,
                    pic=pic
                )
                db.add(user)
                await db.commit()
                await db.refresh(user)

            # Create connector
            new_connector = UserConnector(
                user_id=user.id,
                provider=Provider.GOOGLE,
                provider_id=google_id
            )
            db.add(new_connector)
            await db.commit()
            await db.refresh(user) # Refresh user to get connectors mapped

        # Generate JWT tokens
        access_token = create_access_token(subject=str(user.id))
        refresh_token = create_refresh_token(subject=str(user.id))

        return user, access_token, refresh_token

    except ValueError as e:
        print(f"[AUTH ERROR] Google token verification failed: {e}")
        raise HTTPException(status_code=401, detail=f"Invalid token: {str(e)}")

async def refresh_user_token(refresh_token: str, db: AsyncSession):
    user_id = verify_token(refresh_token, is_refresh=True)
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token")

    result = await db.execute(select(User).filter(User.id == user_id))
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    access_token = create_access_token(subject=str(user.id))
    new_refresh_token = create_refresh_token(subject=str(user.id))

    return user, access_token, new_refresh_token
