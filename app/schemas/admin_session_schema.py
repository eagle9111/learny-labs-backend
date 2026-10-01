from pydantic import BaseModel, ConfigDict
from uuid import UUID
from typing import Optional, List
from datetime import datetime


class AdminSessionTranscriptItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    role: str
    content: str
    created_at: Optional[datetime] = None


class AdminSessionListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    learning_goal: str
    user_id: UUID
    user_name: Optional[str] = None
    user_email: str
    user_role: str
    organization_id: Optional[UUID] = None
    organization_name: Optional[str] = None
    project_id: Optional[UUID] = None
    project_name: Optional[str] = None
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    time_consumed_minutes: float = 0.0
    max_time_minutes: int = 15
    auto_ping_count: int = 0
    has_report: bool = False
    mastery_score: Optional[float] = None
    transcripts_count: int = 0
    is_flagged: bool = False
    flag_reason: Optional[str] = None
    flagged_at: Optional[datetime] = None
    token_allowance_addon: int = 0
    unbanned_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    last_resumed_at: Optional[datetime] = None


class AdminSessionListResponse(BaseModel):
    items: List[AdminSessionListItem]
    total: int
    page: int
    page_size: int
    total_pages: int
    total_tokens_consumed: int = 0
    total_study_minutes: float = 0.0
    blocked_sessions_count: int = 0


class AdminSessionDetailResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    learning_goal: str
    user_id: UUID
    user_name: Optional[str] = None
    user_email: str
    user_role: str
    organization_id: Optional[UUID] = None
    organization_name: Optional[str] = None
    project_id: Optional[UUID] = None
    project_name: Optional[str] = None
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    time_consumed_minutes: float = 0.0
    max_time_minutes: int = 15
    auto_ping_count: int = 0
    is_flagged: bool = False
    flag_reason: Optional[str] = None
    flagged_at: Optional[datetime] = None
    token_allowance_addon: int = 0
    unbanned_token_floor: int = 0
    unbanned_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    last_resumed_at: Optional[datetime] = None
    
    # Report info
    has_report: bool = False
    mastery_score: Optional[float] = None
    report_summary: Optional[str] = None
    report_feedback: Optional[str] = None
    
    # Transcript preview
    transcripts_count: int = 0
    recent_transcripts: List[AdminSessionTranscriptItem] = []
    board_notes_count: int = 0


class AdminSessionToggleFlagRequest(BaseModel):
    reason: Optional[str] = None
    addon_tokens: Optional[int] = None


class AdminSessionToggleFlagResponse(BaseModel):
    session_id: str
    is_flagged: bool
    flag_reason: Optional[str] = None
    flagged_at: Optional[datetime] = None
    token_allowance_addon: int = 0
    unbanned_at: Optional[datetime] = None
    message: Optional[str] = None


class AdminSessionEconomicsItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    user_email: str
    time_consumed_minutes: float
    input_tokens: int
    output_tokens: int
    total_tokens: int
    tokens_cost: float
    expected_session_value: float
    net_margin: float
    is_profitable: bool
    created_at: Optional[datetime] = None


class AdminSessionEconomicsResponse(BaseModel):
    items: List[AdminSessionEconomicsItem]
    total: int
    page: int
    page_size: int
    total_pages: int
    total_tokens_cost: float
    total_expected_revenue: float
    total_net_margin: float
    profitable_count: int
    loss_count: int

