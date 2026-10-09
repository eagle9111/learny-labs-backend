import re
import uuid
from datetime import datetime
from typing import List
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.models.promo_code import PROMO_CODE_MAX_LENGTH, PROMO_CODE_MAX_CREDITS

_CODE_PATTERN = re.compile(r"^[A-Z0-9_-]+$")


def _normalize_code(value: str) -> str:
    cleaned = (value or "").strip().upper()
    if not cleaned:
        raise ValueError("Promo code is required")
    if len(cleaned) > PROMO_CODE_MAX_LENGTH:
        raise ValueError(f"Promo code must be at most {PROMO_CODE_MAX_LENGTH} characters")
    if not _CODE_PATTERN.match(cleaned):
        raise ValueError("Promo code may only contain letters, numbers, '-' and '_'")
    return cleaned


class PromoCodeRedeemRequest(BaseModel):
    code: str

    @field_validator("code")
    @classmethod
    def validate_code(cls, v: str) -> str:
        return _normalize_code(v)


class PromoCodeRedeemResponse(BaseModel):
    code: str
    credits_awarded: int
    new_balance: int
    transaction_id: uuid.UUID


class PromoCodeCreate(BaseModel):
    code: str
    credits: int = Field(ge=1, le=PROMO_CODE_MAX_CREDITS)
    max_redemptions: int = Field(ge=1)
    is_active: bool = True

    @field_validator("code")
    @classmethod
    def validate_code(cls, v: str) -> str:
        return _normalize_code(v)


class PromoCodeUpdate(BaseModel):
    code: str | None = None
    credits: int | None = Field(default=None, ge=1, le=PROMO_CODE_MAX_CREDITS)
    max_redemptions: int | None = Field(default=None, ge=1)
    is_active: bool | None = None

    @field_validator("code")
    @classmethod
    def validate_code(cls, v: str | None) -> str | None:
        return None if v is None else _normalize_code(v)


class PromoCodeAdminResponse(BaseModel):
    id: uuid.UUID
    code: str
    credits: int
    max_redemptions: int
    redemption_count: int
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PromoCodeLimitsResponse(BaseModel):
    max_code_length: int
    max_credits: int


PromoCodeAdminList = List[PromoCodeAdminResponse]
