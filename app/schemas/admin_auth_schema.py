from pydantic import BaseModel, Field
from uuid import UUID
from typing import Optional

class AdminLoginRequest(BaseModel):
    email: str = Field(..., description="Admin email address")
    password: str = Field(..., description="Admin password")

class AdminUserResponse(BaseModel):
    id: UUID
    email: str
    full_name: Optional[str] = None
    pic: Optional[str] = None
    role: str = "super_admin"

    class Config:
        from_attributes = True

class AdminLoginResponse(BaseModel):
    message: str = "Successfully logged in as administrator"
    user: AdminUserResponse
    access_token: str
    refresh_token: Optional[str] = None
    token_type: str = "bearer"
