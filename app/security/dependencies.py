import hashlib
from fastapi import Request, HTTPException, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from app.db.connection import get_db
from app.security.jwt_handler import verify_token
from app.models.user import User
from app.models.token_blocklist import TokenBlocklist
from app.common.enums import OrgUserRole


async def get_current_user(request: Request, db: AsyncSession = Depends(get_db)) -> User:
    # 1. Collect candidate tokens
    candidate_tokens: list[str] = []
    
    # Header token has highest priority
    auth_header = request.headers.get("Authorization") or request.headers.get("authorization")
    if auth_header and auth_header.startswith("Bearer "):
        candidate_tokens.append(auth_header.split(" ", 1)[1].strip())

    # Query param token (for <img>, <a>, <audio>, media elements direct browser loading)
    query_token = request.query_params.get("token")
    if query_token:
        candidate_tokens.append(query_token.strip())

    # User access token cookie
    access_cookie = request.cookies.get("access_token") or request.cookies.get("learny_access_token")
    if access_cookie:
        candidate_tokens.append(access_cookie)

    # Admin access token cookie
    admin_cookie = request.cookies.get("admin_access_token") or request.cookies.get("learny_admin_token")
    if admin_cookie:
        candidate_tokens.append(admin_cookie)

    origin = request.headers.get("origin") or request.headers.get("referer") or "unknown"

    if not candidate_tokens:
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    # 2. Verify candidate tokens and verify they are not blocklisted
    user_id: str | None = None
    for token in candidate_tokens:
        if token:
            uid = verify_token(token, is_refresh=False)
            if uid:
                token_hash = hashlib.sha256(token.encode()).hexdigest()
                block_res = await db.execute(select(TokenBlocklist).filter(TokenBlocklist.jti == token_hash))
                if block_res.scalars().first():
                    continue
                user_id = uid
                break

    if not user_id:
        raise HTTPException(status_code=401, detail="Token expired, revoked, or invalid")
        
    # 3. Fetch the user from the database
    result = await db.execute(
        select(User).options(
            selectinload(User.organization),
            selectinload(User.member_of_organization)
        ).filter(User.id == user_id)
    )
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
        
    if not bool(user.is_active):
        raise HTTPException(status_code=403, detail="Account has been deactivated")

    request.state.authenticated_user_id = str(user.id)
    return user


async def get_current_admin_user(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != OrgUserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Forbidden: Superadmin privileges required")
    if not bool(current_user.is_active):
        raise HTTPException(status_code=403, detail="Account has been deactivated")
    return current_user


async def get_optional_current_user(request: Request, db: AsyncSession = Depends(get_db)) -> User | None:
    try:
        return await get_current_user(request, db)
    except HTTPException:
        return None

