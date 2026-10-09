from typing import Literal
from pydantic import BaseModel, Field


class SimulationFeedback(BaseModel):
    item_id: str | None = Field(default=None, max_length=64)
    title: str = Field(max_length=200)
    status: Literal['running', 'error']
    message: str = Field(default='', max_length=500)
