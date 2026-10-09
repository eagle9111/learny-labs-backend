from pydantic import BaseModel, ConfigDict
from uuid import UUID
from datetime import datetime
from typing import Optional


class SessionBoardHistoryDiagramResponse(BaseModel):
    id: UUID
    session_id: UUID
    content_type: str
    content: str
    status: str = "success"
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class PaginatedSessionDiagramsResponse(BaseModel):
    items: list[SessionBoardHistoryDiagramResponse]
    total: int
    page: int
    page_size: int
    has_more: bool


class SessionBoardHistorySimulationResponse(BaseModel):
    id: UUID
    session_id: UUID
    content_type: str
    content: str
    status: str = "success"
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class PaginatedSessionSimulationsResponse(BaseModel):
    items: list[SessionBoardHistorySimulationResponse]
    total: int
    page: int
    page_size: int
    has_more: bool


class UpdateMediaStatusRequest(BaseModel):
    status: str


class DeleteBatchDiagramsRequest(BaseModel):
    diagram_ids: list[UUID]


class DeleteBatchSimulationsRequest(BaseModel):
    simulation_ids: list[UUID]


