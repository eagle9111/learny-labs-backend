from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from typing import Any
from uuid import UUID
import re

class GoogleLoginRequest(BaseModel):
    token: str = Field(..., min_length=1, max_length=4096)

class OrganizationResponse(BaseModel):
    id: UUID
    org_name: str
    org_email_slug: str
    verification_email: str
    logo_url: str | None = None
    website_url: str | None = None
    is_verified: bool
    max_students: int = 50

    model_config = ConfigDict(from_attributes=True)

class UserResponse(BaseModel):
    id: UUID
    email: str
    full_name: str | None = None
    pic: str | None = None
    role: str = "student"
    organization_id: UUID | None = None
    organization: OrganizationResponse | None = None

    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode='before')
    @classmethod
    def resolve_effective_org(cls, data: Any) -> Any:
        if hasattr(data, 'organization') and hasattr(data, 'member_of_organization'):
            org = getattr(data, 'organization', None) or getattr(data, 'member_of_organization', None)
            if org and getattr(data, 'organization', None) is None:
                return {
                    "id": getattr(data, "id"),
                    "email": getattr(data, "email"),
                    "full_name": getattr(data, "full_name", None),
                    "pic": getattr(data, "pic", None),
                    "role": getattr(data, "role", "student"),
                    "organization_id": getattr(data, "organization_id", None),
                    "organization": org,
                }
        return data

class LoginResponse(BaseModel):
    message: str = "Successfully logged in"
    user: UserResponse
    access_token: str | None = None
    refresh_token: str | None = None

class RefreshTokenRequest(BaseModel):
    refresh_token: str | None = Field(None, max_length=4096)

class OrgRegistrationResponse(BaseModel):
    message: str = "Organization registered successfully. Your account is pending administrator review and approval."
    org_name: str
    verification_email: str

class SendVerificationCodeRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)

class OrgRegistrationRequest(BaseModel):
    org_name: str = Field(..., min_length=1, max_length=150)
    personal_name: str = Field(..., min_length=1, max_length=100)
    org_email_slug: str = Field(..., min_length=1, max_length=100)
    verification_email: str = Field(..., min_length=3, max_length=255)
    verification_code: str = Field(..., min_length=6, max_length=6)
    password: str = Field(..., min_length=8, max_length=128)
    logo_url: str = Field(..., min_length=1, max_length=2048)
    website_url: str | None = Field(None, max_length=2048)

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
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)

class ForgotPasswordRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)

class ChangePasswordRequest(BaseModel):
    old_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)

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
    org_name: str | None = Field(None, min_length=1, max_length=150)
    personal_name: str | None = Field(None, min_length=1, max_length=100)
    logo_url: str | None = Field(None, max_length=2048)
    website_url: str | None = Field(None, max_length=2048)

class DeleteAccountRequest(BaseModel):
    password: str | None = Field(None, max_length=128)
    confirm_text: str | None = Field(None, max_length=100)

class ContactSupportRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    subject: str = Field(..., min_length=2, max_length=200)
    message: str = Field(..., min_length=10, max_length=3000)
    honeypot: str | None = Field(None, max_length=255)


