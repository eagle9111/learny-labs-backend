import logging
from typing import Optional
from fastapi import APIRouter, Depends, Request, Form, File, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.connection import get_db
from app.core.rate_limiter import limiter
from app.common.enums import HelpReportCategory
from app.shared.services.support_service import submit_help_report

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/report")
@limiter.limit("2/minute;6/hour;20/day")
async def handle_help_report(
    request: Request,
    email: str = Form(...),
    subject: str = Form(...),
    message: str = Form(...),
    category: HelpReportCategory = Form(HelpReportCategory.GENERAL_INQUIRY),
    attachment: Optional[UploadFile] = File(None),
    honeypot: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db),
):
    """
    Submit a help request or issue report with an optional attachment (max 5MB).
    Enforces multi-layer defense:
    - IP Rate Limiting: 2 per minute, 6 per hour, 20 per day.
    - Email Rate Limiting: Cooldowns, 3 per 10m, 8 per day.
    - Duplicate Spam Filtering & Disposable Email Domain Blocking.
    - Silent Honeypot Bot Trap.
    """
    return await submit_help_report(
        db=db,
        email=email,
        subject=subject,
        message=message,
        category=category,
        attachment=attachment,
        honeypot=honeypot,
    )
