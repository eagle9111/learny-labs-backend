from pydantic import BaseModel, ConfigDict, Field, field_validator
from uuid import UUID
import re

class GoogleLoginRequest(BaseModel):
    token: str

class OrganizationResponse(BaseModel):
    id: UUID
    org_name: str
    org_email_slug: str
    verification_email: str
    logo_url: str | None = None
    website_url: str | None = None
    is_verified: bool

    class Config:
        from_attributes = True

class UserResponse(BaseModel):
    id: UUID
    email: str
    full_name: str | None = None
    pic: str | None = None
    organization: OrganizationResponse | None = None

    class Config:
        from_attributes = True

class LoginResponse(BaseModel):
    message: str = "Successfully logged in"
    user: UserResponse

class SendVerificationCodeRequest(BaseModel):
    email: str

class OrgRegistrationRequest(BaseModel):
    org_name: str
    personal_name: str
    org_email_slug: str
    verification_email: str
    verification_code: str = Field(..., min_length=6, max_length=6)
    password: str = Field(..., min_length=8)
    logo_url: str = Field(..., min_length=1)
    website_url: str | None = None

    @field_validator('password')
    @classmethod
    def password_complexity(cls, v):
        if not re.search(r"[A-Z]", v):
            raise ValueError('Password must contain at least one uppercase letter')
        if not re.search(r"[a-z]", v):
            raise ValueError('Password must contain at least one lowercase letter')
        if not re.search(r"[0-9]", v):
            raise ValueError('Password must contain at least one digit')
        if not re.search(r"[!@#$%^&*(),.?\":{}|<>]", v):
            raise ValueError('Password must contain at least one special character')
        return v

class JWTLoginRequest(BaseModel):
    email: str
    password: str

class ForgotPasswordRequest(BaseModel):
    email: str

class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str = Field(..., min_length=8)

    @field_validator('new_password')
    @classmethod
    def password_complexity(cls, v):
        if not re.search(r"[A-Z]", v):
            raise ValueError('Password must contain at least one uppercase letter')
        if not re.search(r"[a-z]", v):
            raise ValueError('Password must contain at least one lowercase letter')
        if not re.search(r"[0-9]", v):
            raise ValueError('Password must contain at least one digit')
        if not re.search(r"[!@#$%^&*(),.?\":{}|<>]", v):
            raise ValueError('Password must contain at least one special character')
        return v

class UpdateOrganizationRequest(BaseModel):
    org_name: str | None = None
    personal_name: str | None = None
    logo_url: str | None = None
    website_url: str | None = None

class DeleteAccountRequest(BaseModel):
    password: str | None = None
    confirm_text: str | None = None

