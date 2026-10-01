import uuid
from datetime import datetime
from typing import Optional, List
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.connection import get_db
from app.security.dependencies import get_current_admin_user
from app.models.user import User
from app.common.enums import PaymentFilterStatus, PaymentCurrency
from app.schemas.payment_schema import (
    PaymentTransactionResponse,
    WhishBalanceResponse,
    PaymentRefundRequest,
    PaymentRefundResponse,
    AdminPaymentAnalyticsResponse,
    AdminUserBalancesResponse,
    AdminCreditAdjustmentRequest,
    AdminCreditAdjustmentResponse,
    AdminMoveCreditsRequest,
    AdminMoveCreditsResponse,
    AdminTransferLogsResponse,
    AdminPaymentAuditLogsResponse,
    AdminPaymentAuditLogItem,
)
from app.shared.services.payment_service import (
    get_admin_payment_analytics,
    get_admin_user_balances,
    admin_adjust_user_credits,
    admin_move_user_credits,
    get_admin_payment_transactions,
    get_admin_credit_transfers,
    get_admin_payment_audit_logs,
    refund_payment_transaction,
)
from app.shared.services.whish_client import whish_client

router = APIRouter()


@router.get(
    "/analytics",
    response_model=AdminPaymentAnalyticsResponse,
    summary="Get financial analytics, revenue, remaining and spent credits with date range support",
)
async def get_payment_analytics(
    start_date: Optional[datetime] = Query(None, description="Start date filter (UTC, e.g. 2026-01-01T00:00:00Z)"),
    end_date: Optional[datetime] = Query(None, description="End date filter (UTC, e.g. 2026-12-31T23:59:59Z)"),
    admin_user: User = Depends(get_current_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns platform financial overview:
    - Total money collected ($ USD)
    - Total credits purchased and transferred
    - Total credits remaining across all users in the application
    - Total credits spent in the entire app
    - Success / failure / refund statistics within the specified date range.
    """
    return await get_admin_payment_analytics(
        db=db,
        start_date=start_date,
        end_date=end_date,
    )


@router.get(
    "/users-balances",
    response_model=AdminUserBalancesResponse,
    summary="Get current credit balances and spending for all users",
)
async def get_users_balances(
    search: Optional[str] = Query(None, description="Search user by name, email, or UUID"),
    min_credits: Optional[int] = Query(None, description="Filter users with at least X credits"),
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(20, ge=1, le=100, description="Items per page"),
    admin_user: User = Depends(get_current_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Lists users with their current credit balance, total money spent, and purchase counts.
    Sorted by highest credit holders first. Also reports the total credits remaining in the entire platform.
    """
    return await get_admin_user_balances(
        db=db,
        search=search,
        min_credits=min_credits,
        page=page,
        limit=limit,
    )


@router.post(
    "/users/{user_id}/adjust-credits",
    response_model=AdminCreditAdjustmentResponse,
    summary="Add or deduct credits for a user",
)
async def adjust_user_credits(
    user_id: uuid.UUID,
    body: AdminCreditAdjustmentRequest,
    admin_user: User = Depends(get_current_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Allows admin to grant or deduct credits for a specific user:
    - Positive amount adds credits (e.g. +100).
    - Negative amount deducts credits (e.g. -50).
    - Writes security audit log and dispatches in-app notification to the user.
    """
    return await admin_adjust_user_credits(
        db=db,
        admin_user=admin_user,
        user_id=user_id,
        amount=body.amount,
        reason=body.reason,
    )


@router.post(
    "/move-credits",
    response_model=AdminMoveCreditsResponse,
    summary="Move credits from one user to another",
)
async def move_credits_between_users(
    body: AdminMoveCreditsRequest,
    admin_user: User = Depends(get_current_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Allows admin to transfer credits between two user accounts:
    - Atomically deducts from source and credits destination.
    - Records a CreditTransfer record with admin audit trail.
    - Sends in-app notification to the destination user.
    """
    return await admin_move_user_credits(
        db=db,
        admin_user=admin_user,
        from_user_id=body.from_user_id,
        to_user_id=body.to_user_id,
        credits=body.credits,
        reason=body.reason,
    )


@router.get(
    "/transactions",
    summary="List all payment transaction logs with date range and status filters",
)
async def list_admin_transactions(
    status_filter: Optional[PaymentFilterStatus] = Query(None, alias="status", description="Filter by payment status"),
    search: Optional[str] = Query(None, description="Search by email, external ID, ticket number, plan, or invoice"),
    user_id: Optional[uuid.UUID] = Query(None, description="Filter transactions for a specific user ID"),
    start_date: Optional[datetime] = Query(None, description="Filter transactions created on or after (UTC)"),
    end_date: Optional[datetime] = Query(None, description="Filter transactions created on or before (UTC)"),
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(20, ge=1, le=100, description="Items per page"),
    admin_user: User = Depends(get_current_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns paginated payment transactions with complete audit trail, IP, user-agent, error codes, and responses.
    Supports date range, status, and text search filters.
    """
    items, total = await get_admin_payment_transactions(
        db=db,
        status_filter=status_filter,
        search=search,
        user_id=user_id,
        start_date=start_date,
        end_date=end_date,
        page=page,
        limit=limit,
    )
    return {
        "items": [PaymentTransactionResponse.model_validate(tx) for tx in items],
        "total": total,
        "page": page,
        "limit": limit,
    }


@router.get(
    "/transfers",
    response_model=AdminTransferLogsResponse,
    summary="List all peer-to-peer and admin credit transfer logs",
)
async def list_admin_credit_transfers(
    search: Optional[str] = Query(None, description="Search by sender/recipient email, name, or note"),
    user_id: Optional[uuid.UUID] = Query(None, description="Filter transfers involving this user ID"),
    start_date: Optional[datetime] = Query(None, description="Start date filter (UTC)"),
    end_date: Optional[datetime] = Query(None, description="End date filter (UTC)"),
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(20, ge=1, le=100, description="Items per page"),
    admin_user: User = Depends(get_current_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns paginated credit transfer history across all users, with sender/recipient details and notes.
    """
    items, total = await get_admin_credit_transfers(
        db=db,
        search=search,
        user_id=user_id,
        start_date=start_date,
        end_date=end_date,
        page=page,
        limit=limit,
    )
    return AdminTransferLogsResponse(
        items=items,
        total=total,
        page=page,
        limit=limit,
    )


@router.get(
    "/audit-logs",
    response_model=AdminPaymentAuditLogsResponse,
    summary="List security audit logs for payments and credit operations",
)
async def list_admin_payment_audit_logs(
    event_type: Optional[str] = Query(None, description="Filter by event type (e.g. PAYMENT_SUCCESS, ADMIN_CREDIT_GRANTED)"),
    search: Optional[str] = Query(None, description="Search by user email, IP address, or user agent"),
    start_date: Optional[datetime] = Query(None, description="Start date filter (UTC)"),
    end_date: Optional[datetime] = Query(None, description="End date filter (UTC)"),
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(50, ge=1, le=200, description="Items per page"),
    admin_user: User = Depends(get_current_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns security audit trail entries for payment initiation, settlements, credit grants, and adjustments.
    """
    items, total = await get_admin_payment_audit_logs(
        db=db,
        event_type=event_type,
        search=search,
        start_date=start_date,
        end_date=end_date,
        page=page,
        limit=limit,
    )
    return AdminPaymentAuditLogsResponse(
        items=[AdminPaymentAuditLogItem.model_validate(log) for log in items],
        total=total,
        page=page,
        limit=limit,
    )


@router.get(
    "/balance",
    response_model=WhishBalanceResponse,
    summary="Get Whish merchant account balance",
)
async def get_whish_balance(
    currency: PaymentCurrency = Query(PaymentCurrency.USD, description="Currency to fetch balance for (USD or LBP)"),
    admin_user: User = Depends(get_current_admin_user),
):
    """
    Returns real-time balance for the registered merchant channel on Whish Pay.
    """
    res = await whish_client.get_account_balance(currency=currency)
    balance_val = float(res.get("data", {}).get("balance", 0.0))
    return WhishBalanceResponse(
        status=True,
        currency=currency,
        balance=balance_val,
    )


@router.post(
    "/{transaction_id}/refund",
    response_model=PaymentRefundResponse,
    summary="Refund a payment transaction",
)
async def refund_transaction_endpoint(
    transaction_id: uuid.UUID,
    body: PaymentRefundRequest,
    admin_user: User = Depends(get_current_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Initiates a refund via Whish Pay and reverses allocated credits.
    """
    return await refund_payment_transaction(
        db=db,
        transaction_id=transaction_id,
        refund_reason=body.refund_reason or "Admin initiated refund",
    )

