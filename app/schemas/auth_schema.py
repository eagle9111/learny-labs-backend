from pydantic import BaseModel
from uuid import UUID

class GoogleLoginRequest(BaseModel):
    token: str

class UserResponse(BaseModel):
    id: UUID
    email: str
    full_name: str | None = None
    pic: str | None = None

    class Config:
        from_attributes = True

class LoginResponse(BaseModel):
    message: str = "Successfully logged in"
    user: UserResponse
