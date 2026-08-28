from pydantic import BaseModel, Field

class AdminKPIOverviewResponse(BaseModel):
    total_users: int = Field(..., description="Total non-admin registered users")
    total_active_organizations: int = Field(..., description="Total verified and active organizations")
    total_blocked_organizations: int = Field(..., description="Total deactivated or unverified organizations")
    total_blocked_personal_users: int = Field(..., description="Total deactivated standalone personal users")
    total_sessions: int = Field(..., description="Total tutoring sessions created")
    total_mcq_generated: int = Field(..., description="Total multiple-choice questions generated")

    class Config:
        from_attributes = True
