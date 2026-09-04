from pydantic import BaseModel, Field, ConfigDict
from uuid import UUID
from typing import Optional

class AdminLoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255, description="Admin email address")
    password: str = Field(..., min_length=1, max_length=128, description="Admin password")

class AdminUserResponse(BaseModel):
    id: UUID
    email: str
    full_name: Optional[str] = None
    pic: Optional[str] = None
    role: str = "super_admin"

    model_config = ConfigDict(from_attributes=True)

class AdminLoginResponse(BaseModel):
    message: str = "Successfully logged in as administrator"
    user: AdminUserResponse
    access_token: str
    refresh_token: Optional[str] = None
    token_type: str = "bearer"
