from fastapi import Request, HTTPException, Depends
from sqlalchemy.orm import Session
from app.db.connection import get_db
from app.security.jwt_handler import verify_token
from app.models.user import User

def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    # 1. Extract the access token from the HttpOnly cookies
    token = request.cookies.get("access_token")
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    # 2. Verify the access token
    user_id = verify_token(token, is_refresh=False)
    if not user_id:
        # Token is expired or invalid. 
        # The frontend should catch this 401 and call /auth/refresh
        raise HTTPException(status_code=401, detail="Token expired or invalid")
        
    # 3. Fetch the user from the database
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account has been deactivated")
        
    return user
