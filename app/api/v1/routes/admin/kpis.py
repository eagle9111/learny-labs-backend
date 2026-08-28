from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.connection import get_db
from app.security.dependencies import get_current_admin_user
from app.models.user import User
from app.schemas.admin_kpi_schema import AdminKPIOverviewResponse
from app.shared.services.admin_kpi_service import get_admin_kpis_overview
from app.core.rate_limiter import limiter

router = APIRouter()


@router.get("/overview", response_model=AdminKPIOverviewResponse)
@limiter.limit("30/minute")
async def get_admin_overview_kpis(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user)
):
    """
    Get aggregated KPIs for the Admin Portal overview.
    Requires Superadmin privileges.
    """
    return await get_admin_kpis_overview(db)
