from typing import Optional, List
from pydantic import BaseModel, Field
from app.common.enums import AdminEmailBadgeType


class AdminSendEmailRequest(BaseModel):
    recipient_email: str = Field(..., description="Target email address, comma-separated list, or 'all'")
    subject: str = Field(..., min_length=3, max_length=200, description="Email subject line")
    headline: Optional[str] = Field(None, max_length=150, description="Prominent heading inside email")
    greeting: Optional[str] = Field(None, max_length=100, description="Salutation / Greeting")
    badge_text: Optional[str] = Field(None, max_length=60, description="Visual badge / tag text")
    badge_type: Optional[AdminEmailBadgeType] = Field(AdminEmailBadgeType.ANNOUNCEMENT, description="Badge styling variant")
    body: str = Field(..., min_length=5, description="Main email body text / paragraphs")
    cta_text: Optional[str] = Field(None, max_length=60, description="Call to action button label")
    cta_url: Optional[str] = Field(None, description="Call to action button link URL")
    sign_off: Optional[str] = Field(None, max_length=300, description="Formal ending / signature")
    sender_name: Optional[str] = Field("Learny Labs", description="Sender display name")
    sender_address: Optional[str] = Field("noreply@learny-labs.com", description="Sender address: help@learny-labs.com, sales@learny-labs.com, noreply@learny-labs.com")
    include_unsubscribe: Optional[bool] = Field(False, description="Whether to include 1-line unsubscribe footer and List-Unsubscribe header")


class AdminSendEmailResponse(BaseModel):
    success: bool
    delivered_count: int
    recipients: List[str]
    message: str


class AdminEmailPreviewResponse(BaseModel):
    html: str
