import uuid
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Header, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.connection import get_db
from app.models.user import User
from app.security.dependencies import get_current_user
from app.core.rate_limiter import limiter
from app.schemas.payment_schema import (
    WhishCheckoutRequest,
    WhishCheckoutResponse,
    PaymentReconcileResponse,
    PaymentHistoryResponse,
    UserPaymentTransactionResponse,
    UserFundsResponse,
    TransferRecipientSearchItem,
    CreditTransferRequest,
    CreditTransferResponse,
    CreditTransferHistoryItem,
)
from app.shared.services.payment_service import (
    initiate_whish_checkout,
    process_whish_callback,
    reconcile_transaction,
    get_user_payment_history,
    get_transaction_by_external_id,
)
from app.shared.services.credit_transfer_service import (
    get_user_funds_summary,
    search_transfer_recipients,
    execute_credit_transfer,
    get_user_transfer_history,
)

router = APIRouter()


def _get_client_ip(request: Request) -> Optional[str]:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None
def _verify_whish_callback_ip(request: Request) -> None:
    """
    Validates that the callback originated from a known Whish source IP.
    Blocks unauthenticated abuse of the public callback endpoints.
    """
    from app.core.config import get_settings
    client_ip = _get_client_ip(request)
    allowed = get_settings().whish_callback_allowed_ips
    if client_ip not in allowed:
        import logging
        logging.getLogger("learny.payments").warning(
            f"[Whish Callback] Rejected request from unauthorized IP: {client_ip}"
        )
        raise HTTPException(status_code=403, detail="Callback source IP not authorized.")


@router.post(
    "/whish/checkout",
    response_model=WhishCheckoutResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Initiate Whish Pay checkout session",
)
@limiter.limit("20/minute")
async def checkout_whish(
    body: WhishCheckoutRequest,
    request: Request,
    idempotency_key_header: Optional[str] = Header(None, alias="Idempotency-Key"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Creates a new Whish Pay payment transaction and returns the hosted payment collection URL.
    Enforces USD only, supports Idempotency-Key deduplication, and records client audit data.
    """
    ip_addr = _get_client_ip(request)
    u_agent = request.headers.get("User-Agent")
    effective_idempotency = idempotency_key_header or body.idempotency_key

    return await initiate_whish_checkout(
        db=db,
        user=current_user,
        plan_id=body.plan_id,
        currency=body.currency,
        custom_redirect_url=body.custom_redirect_url,
        ip_address=ip_addr,
        user_agent=u_agent,
        idempotency_key=effective_idempotency,
    )



@router.get(
    "/whish/callback/success",
    summary="Whish Pay success attempt callback",
)
async def whish_success_callback(
    request: Request,
    externalId: str = Query(..., description="Whish transaction externalId reference"),
    db: AsyncSession = Depends(get_db),
):
    """
    Whish calls this unauthenticated GET callback on payment completion.
    The service queries Whish status directly to verify settlement, log all audit data, and credit user.
    """
    ip_addr = _get_client_ip(request)
    u_agent = request.headers.get("User-Agent")

    await process_whish_callback(
        db=db,
        external_id=externalId,
        is_success_callback=True,
        client_ip=ip_addr,
        client_user_agent=u_agent,
    )
    return {"status": "ok", "message": "Success callback processed"}


@router.get(
    "/whish/callback/failure",
    summary="Whish Pay failure attempt callback",
)
async def whish_failure_callback(
    request: Request,
    externalId: str = Query(..., description="Whish transaction externalId reference"),
    db: AsyncSession = Depends(get_db),
):
    """
    Whish calls this unauthenticated GET callback when an attempt fails.
    The attempt failure is logged with full network metadata.
    """
    ip_addr = _get_client_ip(request)
    u_agent = request.headers.get("User-Agent")

    await process_whish_callback(
        db=db,
        external_id=externalId,
        is_success_callback=False,
        client_ip=ip_addr,
        client_user_agent=u_agent,
    )
    return {"status": "ok", "message": "Failure attempt callback received"}



@router.get(
    "/{transaction_id}/status",
    response_model=PaymentReconcileResponse,
    summary="Check and reconcile payment transaction status",
)
async def get_payment_status(
    transaction_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Reconciles transaction with Whish gateway and returns the authoritative state.
    Supports either transaction UUID or externalId reference (e.g. LL-xxxx).
    """
    tx_uuid: Optional[uuid.UUID] = None
    try:
        tx_uuid = uuid.UUID(transaction_id)
    except ValueError:
        pass

    if tx_uuid:
        return await reconcile_transaction(
            db=db,
            transaction_id=tx_uuid,
            requesting_user_id=current_user.id,
        )

    # Look up by external_id
    tx = await get_transaction_by_external_id(db, transaction_id)
    if not tx:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Payment transaction '{transaction_id}' not found",
        )

    return await reconcile_transaction(
        db=db,
        transaction_id=tx.id,
        requesting_user_id=current_user.id,
    )


@router.get(
    "/history",
    response_model=PaymentHistoryResponse,
    summary="Get user payment transaction history",
)
async def get_payment_history(
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(20, ge=1, le=100, description="Items per page"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns paginated payment transactions for the currently authenticated user.
    """
    items, total, current_credits = await get_user_payment_history(
        db=db, user_id=current_user.id, page=page, limit=limit
    )
    return PaymentHistoryResponse(
        items=[UserPaymentTransactionResponse.model_validate(item) for item in items],
        total=total,
        page=page,
        limit=limit,
        user_current_credits=current_credits,
    )


@router.get(
    "/funds",
    response_model=UserFundsResponse,
    summary="Get user funds, credits balance, and usage estimates",
)
async def get_user_funds(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns user's current study credits balance along with estimated live tutoring minutes,
    MCQ question counts, USD equivalent valuation, and lifetime spend metrics.
    """
    return await get_user_funds_summary(db=db, user=current_user)


@router.get(
    "/transfer/search-users",
    response_model=list[TransferRecipientSearchItem],
    summary="Search users for credit transfer by ID, email, or name",
)
async def search_users_for_transfer(
    q: str = Query(..., min_length=1, description="Search term: user UUID, email, or full name"),
    limit: int = Query(15, ge=1, le=50, description="Max search results"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Finds active recipient users matching ID, email, or name. Excludes the current authenticated user.
    Uses parameterized queries to safeguard against SQL injection.
    """
    return await search_transfer_recipients(
        db=db,
        current_user_id=current_user.id,
        query=q,
        limit=limit,
    )


@router.post(
    "/transfer",
    response_model=CreditTransferResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Transfer study credits to another user (minimum 25 credits)",
)
@limiter.limit("25/minute")
async def transfer_credits(
    body: CreditTransferRequest,
    request: Request,
    idempotency_key_header: Optional[str] = Header(None, alias="Idempotency-Key"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Transfers credits from the authenticated user to a target recipient user:
    - Minimum transfer is 25 credits, maximum 1,000,000.
    - Idempotency key deduplication prevents double transfers.
    - Cannot transfer to yourself.
    - Ensures sender has sufficient credits.
    - Atomically updates balances with row locking, records credit transfer, security audit log, and in-app notification.
    """
    effective_idempotency = idempotency_key_header or body.idempotency_key
    return await execute_credit_transfer(
        db=db,
        sender=current_user,
        recipient_id=body.recipient_id,
        credits=body.credits,
        note=body.note,
        idempotency_key=effective_idempotency,
    )



@router.get(
    "/transfer/history",
    response_model=list[CreditTransferHistoryItem],
    summary="Get user credit transfer history (sent and received)",
)
async def get_transfer_history(
    limit: int = Query(50, ge=1, le=100, description="Max history items"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns history of credit transfers sent and received by the current user.
    """
    return await get_user_transfer_history(db=db, user_id=current_user.id, limit=limit)

