from pydantic import BaseModel, Field, ConfigDict

class AdminKPIOverviewResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    total_users: int = Field(..., description="Total non-admin registered users")
    total_active_organizations: int = Field(..., description="Total verified and active organizations")
    total_blocked_organizations: int = Field(..., description="Total deactivated or unverified organizations")
    total_blocked_personal_users: int = Field(..., description="Total deactivated standalone personal users")
    total_sessions: int = Field(..., description="Total tutoring sessions created")
    total_mcq_generated: int = Field(..., description="Total multiple-choice questions generated")
    average_user_rating: float = Field(0.0, description="Average user review rating from 1 to 5")
    total_reviews_count: int = Field(0, description="Total app reviews submitted")
