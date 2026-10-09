import uuid
import logging
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Tuple, Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func, desc, or_, and_, update
from sqlalchemy.orm import aliased, selectinload
from fastapi import HTTPException, status

from app.models.payment_transaction import PaymentTransaction
from app.models.pricing_plan import PricingPlan
from app.models.user import User
from app.models.credit_transfer import CreditTransfer
from app.models.notification import Notification
from app.models.session import Session
from app.models.security_audit import SecurityAuditLog
from app.common.enums import (
    PaymentStatus,
    PaymentCurrency,
    PaymentProvider,
    PaymentFilterStatus,
    NotificationType,
    NotificationStatus,
)
from app.schemas.payment_schema import (
    WhishCheckoutResponse,
    PaymentTransactionResponse,
    PaymentReconcileResponse,
    PaymentRefundResponse,
    AdminPaymentAnalyticsResponse,
    AdminUserBalanceItem,
    AdminUserBalancesResponse,
    AdminCreditAdjustmentResponse,
    AdminMoveCreditsResponse,
    AdminTransferLogItem,
    AdminTransferLogsResponse,
    AdminPaymentAuditLogItem,
    AdminPaymentAuditLogsResponse,
)

from app.shared.services.whish_client import whish_client, WhishPayClientError
from app.shared.services.pricing_service import is_sale_valid_with_grace
from app.core.config import get_settings

logger = logging.getLogger("learny.payment_service")
settings = get_settings()


async def get_transaction_by_external_id(
    db: AsyncSession, external_id: str
) -> Optional[PaymentTransaction]:
    """Retrieves a payment transaction by its unique external reference."""
    stmt = select(PaymentTransaction).where(PaymentTransaction.external_id == external_id)
    result = await db.execute(stmt)
    return result.scalars().first()


async def get_transaction_by_id(
    db: AsyncSession, transaction_id: uuid.UUID
) -> Optional[PaymentTransaction]:
    """Retrieves a payment transaction by primary key UUID."""
    stmt = select(PaymentTransaction).where(PaymentTransaction.id == transaction_id)
    result = await db.execute(stmt)
    return result.scalars().first()


async def initiate_whish_checkout(
    db: AsyncSession,
    user: User,
    plan_id: uuid.UUID,
    currency: PaymentCurrency = PaymentCurrency.USD,
    custom_redirect_url: Optional[str] = None,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
    idempotency_key: Optional[str] = None,
) -> WhishCheckoutResponse:
    """
    Creates a new Whish Pay checkout session for the user purchasing a PricingPlan.
    Strictly accepts only USD ($) currency.
    Supports idempotency keys to prevent duplicate checkout sessions and duplicate billing.
    Saves full audit trail for the initiation.
    """
    # 0. Idempotency Check: if key provided, check for recent active or successful session
    clean_idempotency_key = idempotency_key.strip() if idempotency_key else None
    if clean_idempotency_key:
        # Serialize keyed checkouts for this user before checking for a replay.
        locked_user = (await db.execute(
            select(User).where(User.id == user.id).with_for_update()
            .execution_options(populate_existing=True)
        )).scalars().first()
        if locked_user is None:
            raise HTTPException(status_code=404, detail="User not found")
        existing_tx_stmt = (
            select(PaymentTransaction)
            .where(
                PaymentTransaction.user_id == user.id,
                PaymentTransaction.idempotency_key == clean_idempotency_key,
            )
        )
        existing_tx = (await db.execute(existing_tx_stmt)).scalars().first()
        if existing_tx:
            # Check if pending checkout is still fresh (< 30 minutes old)
            tx_age_seconds = (datetime.now(timezone.utc) - existing_tx.created_at).total_seconds()
            if existing_tx.status == PaymentStatus.PENDING.value and tx_age_seconds < 1800:
                logger.info(
                    f"[Payment Idempotency] Replay returned active checkout for user {user.email} with key {clean_idempotency_key}."
                )
                db.add(SecurityAuditLog(
                    user_email=user.email,
                    event_type="CHECKOUT_IDEMPOTENCY_REPLAY",
                    ip_address=ip_address,
                    user_agent=user_agent or "IdempotencyService",
                ))
                await db.commit()
                return WhishCheckoutResponse(
                    transaction_id=existing_tx.id,
                    external_id=existing_tx.external_id,
                    collect_url=existing_tx.collect_url or "",
                    amount=existing_tx.amount,
                    currency=PaymentCurrency(existing_tx.currency),
                    credits=existing_tx.credits,
                    status=PaymentStatus(existing_tx.status),
                    plan_name=existing_tx.plan_name or "Credit Package",
                )
            elif existing_tx.status == PaymentStatus.SUCCESS.value:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This checkout session was already completed successfully. Credits are in your balance.",
                )

    # 1. Enforce USD only
    if currency != PaymentCurrency.USD:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only USD ($) transactions are accepted.",
        )

    # 2. Fetch and validate pricing plan
    plan_stmt = select(PricingPlan).where(PricingPlan.id == plan_id)
    plan_res = await db.execute(plan_stmt)
    plan = plan_res.scalars().first()

    if not plan or not plan.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The requested pricing plan is currently unavailable."
        )


    # 3. Determine effective price (including active sale or grace window)
    is_sale = is_sale_valid_with_grace(plan, grace_minutes=5)
    charged_price = (
        plan.sale_price_usd
        if (is_sale and plan.sale_price_usd is not None)
        else plan.price_usd
    )

    # 4. Generate unique transaction reference (externalId)
    external_id = f"LL-{uuid.uuid4().hex[:16]}"
    invoice_title = f"Learny Labs - {plan.name} ({plan.credits} Credits)"

    # 5. Construct Whish callback and redirect URLs (Whish rejects localhost with 403 Forbidden)
    api_base = (
        settings.API_PUBLIC_URL.rstrip("/")
        if (settings.API_PUBLIC_URL and settings.API_PUBLIC_URL.startswith("https://"))
        else "https://api.learny-labs.com"
    )
    app_base = (
        settings.APP_PUBLIC_URL.rstrip("/")
        if (settings.APP_PUBLIC_URL and settings.APP_PUBLIC_URL.startswith("https://"))
        else "https://learny-labs.com"
    )

    success_callback = f"{api_base}/api/v1/payments/whish/callback/success?externalId={external_id}"
    failure_callback = f"{api_base}/api/v1/payments/whish/callback/failure?externalId={external_id}"

    # Redirect URLs: where Whish sends the USER's browser after payment completes.
    # Success: send to workspace dashboard with reconciliation params.
    # Failure: send to workspace payment page with failure indicator so user can retry.
    workspace_base = app_base.replace("://", "://workspace.") if "workspace." not in app_base else app_base
    default_workspace_success = f"{workspace_base}/sessions?payment=success&externalId={external_id}"
    default_workspace_failure = f"{workspace_base}/payment?payment=failure&externalId={external_id}"

    def _sanitize_whish_redirect_url(url: Optional[str], fallback: str) -> str:
        """
        Whish requires redirect and callback URLs to be publicly reachable HTTPS addresses.
        Any URL containing localhost, loopback, or non-https protocol is rejected by Whish with HTTP 403 Forbidden.
        """
        if not url:
            return fallback
        clean = url.strip()
        if not clean.startswith("https://"):
            return fallback
        lower = clean.lower()
        if any(blocked in lower for blocked in ["localhost", "127.0.0.1", "0.0.0.0", "::1", ".local"]):
            return fallback
        return clean

    success_redirect = _sanitize_whish_redirect_url(
        custom_redirect_url,
        default_workspace_success,
    )
    failure_redirect = _sanitize_whish_redirect_url(
        None,
        default_workspace_failure,
    )


    now_iso = datetime.now(timezone.utc).isoformat()
    initial_audit_log: List[Dict[str, Any]] = [
        {
            "event": "CHECKOUT_INITIATED",
            "timestamp": now_iso,
            "user_email": user.email,
            "plan_id": str(plan.id),
            "plan_name": plan.name,
            "amount_usd": charged_price,
            "credits": plan.credits,
            "ip_address": ip_address,
            "user_agent": user_agent,
        }
    ]

    # 6. Call Whish Pay API
    try:
        whish_res = await whish_client.create_payment(
            amount=charged_price,
            currency=PaymentCurrency.USD,
            external_id=external_id,
            invoice=invoice_title,
            success_callback_url=success_callback,
            failure_callback_url=failure_callback,
            success_redirect_url=success_redirect,
            failure_redirect_url=failure_redirect,
        )
    except WhishPayClientError as e:
        logger.error(f"[Payment] Failed to initiate Whish payment for user {user.email}: {e}")
        # Log failed attempt audit
        initial_audit_log.append({
            "event": "CHECKOUT_GATEWAY_ERROR",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "error": str(e),
            "error_code": e.code,
            "dialog": e.dialog,
        })
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Payment initialization failed: {e}"
        )

    collect_url = whish_res.get("data", {}).get("collectUrl")
    if not collect_url:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Whish gateway did not return a valid payment collection URL."
        )

    initial_audit_log.append({
        "event": "COLLECT_URL_GENERATED",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "collect_url": collect_url,
    })

    # 7. Record transaction in database with all captured metadata
    transaction = PaymentTransaction(
        id=uuid.uuid4(),
        user_id=user.id,
        user_email=user.email,
        plan_id=plan.id,
        plan_name=plan.name,
        external_id=external_id,
        provider=PaymentProvider.WHISH.value,
        amount=charged_price,
        currency=PaymentCurrency.USD.value,
        status=PaymentStatus.PENDING.value,
        credits=plan.credits,
        invoice=invoice_title,
        collect_url=collect_url,
        idempotency_key=clean_idempotency_key,
        ip_address=ip_address,
        user_agent=user_agent,
        audit_trail=initial_audit_log,
        raw_response=whish_res,
    )

    db.add(transaction)

    # 8. Record in security audit log
    db.add(SecurityAuditLog(
        user_email=user.email,
        event_type="PAYMENT_INITIATED",
        ip_address=ip_address,
        user_agent=user_agent,
    ))

    await db.commit()
    await db.refresh(transaction)

    logger.info(
        f"[Payment] Initiated: tx_id={transaction.id}, externalId={external_id}, user={user.email}, amount=${charged_price:.2f} USD."
    )

    return WhishCheckoutResponse(
        transaction_id=transaction.id,
        external_id=external_id,
        collect_url=collect_url,
        amount=charged_price,
        currency=PaymentCurrency.USD,
        credits=plan.credits,
        status=PaymentStatus.PENDING,
        plan_name=plan.name,
    )


async def process_whish_callback(
    db: AsyncSession,
    external_id: str,
    is_success_callback: bool,
    client_ip: Optional[str] = None,
    client_user_agent: Optional[str] = None,
) -> Optional[PaymentTransaction]:
    """
    Handles Whish Pay GET callback for success or failure attempt.
    Saves comprehensive transaction logs for every attempt or settlement.
    """
    # Serialize callbacks and refresh any transaction already in the identity map.
    result = await db.execute(
        select(PaymentTransaction)
        .where(PaymentTransaction.external_id == external_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    transaction = result.scalars().first()
    if not transaction:
        logger.warning(f"[Payment Callback] Transaction not found for externalId: {external_id}")
        return None

    # Load existing audit trail
    audit_events: List[Dict[str, Any]] = list(transaction.audit_trail or [])
    transaction.callback_count = (transaction.callback_count or 0) + 1

    callback_time = datetime.now(timezone.utc).isoformat()
    audit_events.append({
        "event": "CALLBACK_RECEIVED",
        "timestamp": callback_time,
        "is_success_signal": is_success_callback,
        "client_ip": client_ip,
        "user_agent": client_user_agent,
        "attempt_count": transaction.callback_count,
    })

    # Successful and refunded transactions cannot award credits again.
    if transaction.status in (PaymentStatus.SUCCESS.value, PaymentStatus.REFUNDED.value):
        logger.info(f"[Payment Callback] Transaction {external_id} already settled. Skipping re-credit.")
        audit_events.append({
            "event": "CALLBACK_IGNORED_ALREADY_SETTLED",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
        transaction.audit_trail = audit_events
        await db.commit()
        return transaction

    # Independently query Whish for authoritative status
    try:
        status_res = await whish_client.get_payment_status(
            currency=transaction.currency, external_id=external_id
        )
    except Exception as e:
        logger.error(f"[Payment Callback] Error querying Whish status for {external_id}: {e}")
        audit_events.append({
            "event": "STATUS_QUERY_ERROR",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "error": str(e),
        })
        transaction.audit_trail = audit_events
        await db.commit()
        return transaction

    envelope_status = status_res.get("status") is True
    code = status_res.get("code")
    dialog = status_res.get("dialog")
    dialog_msg = dialog.get("message") if isinstance(dialog, dict) else None

    data = status_res.get("data")
    if not isinstance(data, dict):
        data = {}

    collect_status = str(data.get("collectStatus") or "").lower()
    payer_phone = data.get("payerPhoneNumber")

    if payer_phone:
        transaction.payer_phone_number = str(payer_phone)

    audit_events.append({
        "event": "WHISH_STATUS_CHECKED",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "envelope_status": envelope_status,
        "collect_status": collect_status,
        "payer_phone_number": payer_phone,
        "code": code,
        "dialog": dialog,
        "raw_status_response": status_res,
    })

    # Process outcome strictly adhering to Whish Pay API specification:
    # 1. SUCCESS: collect_status == "success"
    if envelope_status and collect_status == "success":
        transaction.status = PaymentStatus.SUCCESS.value
        transaction.settled_at = datetime.now(timezone.utc)
        transaction.error_code = None
        transaction.error_message = None

        # Award purchased credits to user
        user = (await db.execute(
            select(User).where(User.id == transaction.user_id).with_for_update()
            .execution_options(populate_existing=True)
        )).scalars().first()
        if user is None:
            await db.rollback()
            raise HTTPException(status_code=409, detail="Payment owner is unavailable")
        if user:
            user.credits = (user.credits or 0) + transaction.credits
            logger.info(
                f"[Payment] Succeeded: User {user.email} awarded {transaction.credits} credits. "
                f"New balance: {user.credits}."
            )

        audit_events.append({
            "event": "PAYMENT_SETTLED_SUCCESS",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "credits_awarded": transaction.credits,
            "user_id": str(transaction.user_id),
        })

        # Save security audit log for success
        db.add(SecurityAuditLog(
            user_email=transaction.user_email,
            event_type="PAYMENT_SUCCESS",
            ip_address=client_ip or transaction.ip_address,
            user_agent=client_user_agent or "WhishGateway/v1.4.4",
        ))

    # 2. REFUNDED: collect_status == "refunded"
    elif collect_status == "refunded":
        transaction.status = PaymentStatus.REFUNDED.value
        transaction.settled_at = datetime.now(timezone.utc)

    # 3. FAILED:
    # Whish returns collectStatus == "failed" (expired unpaid link)
    # OR envelope status: false with any operation code other than "500" (rejection, invalid OTP, cancel, etc.)
    elif collect_status == "failed" or (not envelope_status and code and str(code) != "500"):
        transaction.status = PaymentStatus.FAILED.value
        transaction.settled_at = datetime.now(timezone.utc)
        transaction.error_code = str(code) if code else "payment_failed"
        transaction.error_message = dialog_msg or "Payment attempt failed or expired unpaid."

        logger.warning(
            f"[Payment] Transaction {external_id} FAILED: code={transaction.error_code}, reason={transaction.error_message}"
        )

        audit_events.append({
            "event": "PAYMENT_SETTLED_FAILED",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "error_code": transaction.error_code,
            "error_message": transaction.error_message,
        })

        # Save security audit log for failure
        db.add(SecurityAuditLog(
            user_email=transaction.user_email,
            event_type="PAYMENT_FAILED",
            ip_address=client_ip or transaction.ip_address,
            user_agent=client_user_agent or "WhishGateway/v1.4.4",
        ))

    # 4. PENDING / TRANSIENT (collectStatus == 'pending', or envelope status: false with code 500)
    else:
        # Check if transaction exceeded the maximum Whish payment validity window (20 minutes).
        now = datetime.now(timezone.utc)
        created_time = transaction.created_at
        if created_time and created_time.tzinfo is None:
            created_time = created_time.replace(tzinfo=timezone.utc)

        is_stale = created_time and (now - created_time) > timedelta(minutes=20)
        if is_stale:
            transaction.status = PaymentStatus.FAILED.value
            transaction.settled_at = now
            transaction.error_code = "session_expired"
            transaction.error_message = "Payment session expired unpaid."
            audit_events.append({
                "event": "PAYMENT_AUTO_EXPIRED",
                "timestamp": now.isoformat(),
                "reason": "Exceeded 20-minute validity window without settlement",
            })
        else:
            transaction.status = PaymentStatus.PENDING.value
            audit_events.append({
                "event": "PAYMENT_ATTEMPT_STILL_PENDING",
                "timestamp": now.isoformat(),
                "collect_status": collect_status,
                "envelope_status": envelope_status,
                "code": code,
            })

    transaction.audit_trail = audit_events
    transaction.raw_response = status_res
    await db.commit()
    await db.refresh(transaction)

    if envelope_status and collect_status == "success":
        # Dispatch thank-you confirmation email with ticket number
        try:
            import asyncio
            from app.shared.services.email_service import send_payment_receipt_email
            asyncio.create_task(
                send_payment_receipt_email(
                    to_email=transaction.user_email,
                    ticket_number=transaction.external_id,
                    plan_name=transaction.plan_name or "Credit Package",
                    credits=transaction.credits,
                    amount_usd=transaction.amount,
                    user_name=user.full_name if user else None,
                )
            )
        except Exception as email_err:
            logger.warning(f"[Payment] Failed to dispatch payment receipt email: {email_err}")

    return transaction


async def reconcile_transaction(
    db: AsyncSession, transaction_id: uuid.UUID, requesting_user_id: Optional[uuid.UUID] = None
) -> PaymentReconcileResponse:
    """
    Directly reconciles transaction with Whish gateway and updates local state.
    Returns complete credit and status info for frontend auto-refresh.
    """
    transaction = await get_transaction_by_id(db, transaction_id)
    if not transaction:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment transaction not found")

    if requesting_user_id and transaction.user_id != requesting_user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    # If already completed, return current state
    if transaction.status == PaymentStatus.SUCCESS.value:
        user = await db.get(User, transaction.user_id)
        user_credits = user.credits if user else 0
        return PaymentReconcileResponse(
            transaction_id=transaction.id,
            external_id=transaction.external_id,
            status=PaymentStatus.SUCCESS,
            credits=transaction.credits,
            credits_awarded=transaction.credits,
            user_current_credits=user_credits,
            payer_phone_number=transaction.payer_phone_number,
            message="Payment completed successfully.",
            error_message=None,
        )

    # Sync with Whish API
    updated = await process_whish_callback(
        db, external_id=transaction.external_id, is_success_callback=True
    )
    current_tx = updated or transaction

    user = await db.get(User, current_tx.user_id)
    user_credits = user.credits if user else 0

    return PaymentReconcileResponse(
        transaction_id=current_tx.id,
        external_id=current_tx.external_id,
        status=PaymentStatus(current_tx.status),
        credits=current_tx.credits if current_tx.status == PaymentStatus.SUCCESS.value else 0,
        credits_awarded=current_tx.credits if current_tx.status == PaymentStatus.SUCCESS.value else 0,
        user_current_credits=user_credits,
        payer_phone_number=current_tx.payer_phone_number,
        message=current_tx.error_message or f"Payment status is {current_tx.status}.",
        error_message=current_tx.error_message,
    )


async def get_user_payment_history(
    db: AsyncSession, user_id: uuid.UUID, page: int = 1, limit: int = 20
) -> Tuple[List[PaymentTransaction], int, int]:
    """
    Returns paginated payment transactions for a given user along with total count and current balance.
    Automatically cleans up any stale pending transactions older than 20 minutes so they don't remain pending forever.
    """
    now = datetime.now(timezone.utc)
    stale_cutoff = now - timedelta(minutes=20)

    # Auto-expire any stale pending transactions older than 20 minutes for this user
    try:
        expire_stmt = (
            update(PaymentTransaction)
            .where(
                PaymentTransaction.user_id == user_id,
                PaymentTransaction.status == PaymentStatus.PENDING.value,
                PaymentTransaction.created_at <= stale_cutoff,
            )
            .values(
                status=PaymentStatus.FAILED.value,
                error_code="session_expired",
                error_message="Payment session expired unpaid.",
                settled_at=now,
            )
        )
        await db.execute(expire_stmt)
        await db.commit()
    except Exception as e:
        logger.warning(f"[Payment History] Failed to auto-expire stale transactions: {e}")
        await db.rollback()

    offset = (page - 1) * limit

    # Count total
    count_stmt = select(func.count(PaymentTransaction.id)).where(PaymentTransaction.user_id == user_id)
    total_res = await db.execute(count_stmt)
    total = total_res.scalar() or 0

    # Fetch items
    items_stmt = (
        select(PaymentTransaction)
        .where(PaymentTransaction.user_id == user_id)
        .order_by(desc(PaymentTransaction.created_at))
        .offset(offset)
        .limit(limit)
    )
    items_res = await db.execute(items_stmt)
    items = list(items_res.scalars().all())

    # Get current user credits
    user = await db.get(User, user_id)
    current_credits = user.credits if user else 0

    return items, total, current_credits


async def refund_payment_transaction(
    db: AsyncSession, transaction_id: uuid.UUID, refund_reason: str
) -> PaymentRefundResponse:
    """
    Issues a refund on Whish and marks the transaction as refunded.
    Deducts previously awarded credits from the user safely.
    Logs full audit trail for the refund.
    """
    transaction = await get_transaction_by_id(db, transaction_id)
    if not transaction:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment transaction not found")

    if transaction.status != PaymentStatus.SUCCESS.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot refund transaction with status '{transaction.status}'. Only successful payments can be refunded.",
        )

    try:
        whish_res = await whish_client.refund_payment(
            currency=transaction.currency,
            external_id=transaction.external_id,
            refund_reason=refund_reason,
        )
    except WhishPayClientError as e:
        logger.error(f"[Payment Refund] Failed to execute refund on Whish: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Refund request rejected by Whish: {e}",
        )

    retrieved = bool(whish_res.get("retrieved", False))

    # Confirm settlement status directly from Whish status endpoint
    try:
        status_res = await whish_client.get_payment_status(
            currency=transaction.currency,
            external_id=transaction.external_id,
        )
        data = status_res.get("data") if isinstance(status_res.get("data"), dict) else {}
        collect_status = str(data.get("collectStatus") or "").lower()
        if collect_status != "refunded":
            logger.warning(f"[Payment Refund] Whish refund API succeeded but collectStatus is '{collect_status}'")
    except Exception as status_err:
        logger.warning(f"[Payment Refund] Status re-verification warning: {status_err}")

    # Mark refunded in database
    transaction.status = PaymentStatus.REFUNDED.value
    transaction.refund_reason = refund_reason
    transaction.settled_at = datetime.now(timezone.utc)

    # Append audit trail
    audit_events: List[Dict[str, Any]] = list(transaction.audit_trail or [])
    audit_events.append({
        "event": "PAYMENT_REFUNDED",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "refund_reason": refund_reason,
        "retrieved_replay": retrieved,
        "raw_whish_response": whish_res,
    })
    transaction.audit_trail = audit_events

    # Safely deduct the awarded credits
    user = await db.get(User, transaction.user_id)
    if user:
        user.credits = max(0, (user.credits or 0) - transaction.credits)
        logger.info(
            f"[Payment Refund] Deducted {transaction.credits} credits from {user.email}. Remaining balance: {user.credits}."
        )

    # Security audit log
    db.add(SecurityAuditLog(
        user_email=transaction.user_email,
        event_type="PAYMENT_REFUNDED",
        ip_address=None,
        user_agent="AdminPortal",
    ))

    await db.commit()
    await db.refresh(transaction)

    return PaymentRefundResponse(
        transaction_id=transaction.id,
        external_id=transaction.external_id,
        status=PaymentStatus.REFUNDED,
        retrieved=retrieved,
        message="Refund processed successfully.",
    )


async def get_admin_payment_analytics(
    db: AsyncSession,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
) -> AdminPaymentAnalyticsResponse:
    """
    Computes financial metrics, revenue collected, transaction success/failure counts,
    total credits purchased, transferred, total credits remaining in all app, and total credits spent.
    Supports optional UTC date range filters.
    """
    if start_date and start_date.tzinfo is None:
        start_date = start_date.replace(tzinfo=timezone.utc)
    if end_date and end_date.tzinfo is None:
        end_date = end_date.replace(tzinfo=timezone.utc)

    # 1. Base date range conditions for payment transactions
    tx_conditions = []
    if start_date:
        tx_conditions.append(PaymentTransaction.created_at >= start_date)
    if end_date:
        tx_conditions.append(PaymentTransaction.created_at <= end_date)

    # 2. Total money collected from successful payments ($ USD)
    money_stmt = (
        select(func.coalesce(func.sum(PaymentTransaction.amount), 0.0))
        .where(PaymentTransaction.status == PaymentStatus.SUCCESS.value, *tx_conditions)
    )
    total_money = float((await db.execute(money_stmt)).scalar() or 0.0)

    # 3. Transaction counts by status
    counts_stmt = (
        select(PaymentTransaction.status, func.count(PaymentTransaction.id))
        .where(*tx_conditions)
        .group_by(PaymentTransaction.status)
    )
    counts_res = await db.execute(counts_stmt)
    status_map = {row[0]: int(row[1]) for row in counts_res.all()}
    succ_count = status_map.get(PaymentStatus.SUCCESS.value, 0)
    fail_count = status_map.get(PaymentStatus.FAILED.value, 0)
    ref_count = status_map.get(PaymentStatus.REFUNDED.value, 0)
    total_tx_count = sum(status_map.values())

    # 4. Total refunded amount
    ref_stmt = (
        select(func.coalesce(func.sum(PaymentTransaction.amount), 0.0))
        .where(PaymentTransaction.status == PaymentStatus.REFUNDED.value, *tx_conditions)
    )
    total_refunded = float((await db.execute(ref_stmt)).scalar() or 0.0)

    # 5. Total credits purchased in the specified range
    purchased_stmt = (
        select(func.coalesce(func.sum(PaymentTransaction.credits), 0))
        .where(PaymentTransaction.status == PaymentStatus.SUCCESS.value, *tx_conditions)
    )
    credits_purchased = int((await db.execute(purchased_stmt)).scalar() or 0)

    # 6. Total credits transferred peer-to-peer in the specified range
    transfer_conditions = []
    if start_date:
        transfer_conditions.append(CreditTransfer.created_at >= start_date)
    if end_date:
        transfer_conditions.append(CreditTransfer.created_at <= end_date)

    transfer_stmt = (
        select(func.coalesce(func.sum(CreditTransfer.credits), 0))
        .where(*transfer_conditions)
    )
    credits_transferred = int((await db.execute(transfer_stmt)).scalar() or 0)

    # 7. Total credits remaining across all active users in the entire application
    remaining_stmt = select(func.coalesce(func.sum(User.credits), 0)).where(User.is_active == True)
    credits_remaining = int((await db.execute(remaining_stmt)).scalar() or 0)

    # 8. Total credits spent across the app (tutoring session consumption + delta)
    all_time_purchased_stmt = (
        select(func.coalesce(func.sum(PaymentTransaction.credits), 0))
        .where(PaymentTransaction.status == PaymentStatus.SUCCESS.value)
    )
    all_time_purchased = int((await db.execute(all_time_purchased_stmt)).scalar() or 0)

    tutoring_consumed_stmt = select(func.coalesce(func.sum(Session.time_consumed_minutes), 0.0))
    tutoring_minutes = float((await db.execute(tutoring_consumed_stmt)).scalar() or 0.0)

    credits_spent = max(int(tutoring_minutes), max(0, all_time_purchased - credits_remaining))

    return AdminPaymentAnalyticsResponse(
        start_date=start_date,
        end_date=end_date,
        total_money_collected_usd=total_money,
        total_transactions_count=total_tx_count,
        successful_transactions_count=succ_count,
        failed_transactions_count=fail_count,
        refunded_transactions_count=ref_count,
        total_refunded_amount_usd=total_refunded,
        total_credits_purchased=credits_purchased,
        total_credits_transferred=credits_transferred,
        total_credits_remaining_in_app=credits_remaining,
        total_credits_spent_in_app=credits_spent,
    )


async def get_admin_user_balances(
    db: AsyncSession,
    search: Optional[str] = None,
    min_credits: Optional[int] = None,
    page: int = 1,
    limit: int = 20,
) -> AdminUserBalancesResponse:
    """
    Returns paginated user list with their current credit balances, total USD spent,
    and purchase counts.
    """
    offset = (page - 1) * limit
    base_query = select(User)

    if search and search.strip():
        clean_search = search.strip()
        term = f"%{clean_search}%"
        uuid_obj = None
        try:
            uuid_obj = uuid.UUID(clean_search)
        except ValueError:
            pass

        if uuid_obj:
            base_query = base_query.where(
                or_(
                    User.id == uuid_obj,
                    User.email.ilike(term),
                    User.full_name.ilike(term),
                )
            )
        else:
            base_query = base_query.where(
                or_(
                    User.email.ilike(term),
                    User.full_name.ilike(term),
                )
            )

    if min_credits is not None:
        base_query = base_query.where(User.credits >= min_credits)

    # Count matching users
    count_stmt = select(func.count()).select_from(base_query.subquery())
    total_users = (await db.execute(count_stmt)).scalar() or 0

    # Query page ordered by highest credits first
    stmt = (
        base_query
        .order_by(desc(User.credits), User.email.asc())
        .offset(offset)
        .limit(limit)
    )
    users_page = (await db.execute(stmt)).scalars().all()

    # Total credits remaining across all active users
    total_remaining_stmt = select(func.coalesce(func.sum(User.credits), 0)).where(User.is_active == True)
    total_credits_all = int((await db.execute(total_remaining_stmt)).scalar() or 0)

    # Aggregated spending per user in page
    user_ids = [u.id for u in users_page]
    spend_map: Dict[uuid.UUID, float] = {}
    count_map: Dict[uuid.UUID, int] = {}
    if user_ids:
        stats_stmt = (
            select(
                PaymentTransaction.user_id,
                func.coalesce(func.sum(PaymentTransaction.amount), 0.0),
                func.count(PaymentTransaction.id),
            )
            .where(
                PaymentTransaction.user_id.in_(user_ids),
                PaymentTransaction.status == PaymentStatus.SUCCESS.value,
            )
            .group_by(PaymentTransaction.user_id)
        )
        stats_res = await db.execute(stats_stmt)
        for uid, spent, purchases in stats_res.all():
            spend_map[uid] = float(spent)
            count_map[uid] = int(purchases)

    items = [
        AdminUserBalanceItem(
            user_id=u.id,
            email=u.email,
            full_name=u.full_name,
            role=u.role.value if hasattr(u.role, "value") else str(u.role),
            credits=u.credits or 0,
            is_active=u.is_active,
            total_spent_usd=spend_map.get(u.id, 0.0),
            total_purchases_count=count_map.get(u.id, 0),
        )
        for u in users_page
    ]

    return AdminUserBalancesResponse(
        items=items,
        total=total_users,
        page=page,
        limit=limit,
        total_credits_remaining_in_app=total_credits_all,
    )


async def admin_adjust_user_credits(
    db: AsyncSession,
    admin_user: User,
    user_id: uuid.UUID,
    amount: int,
    reason: str,
) -> AdminCreditAdjustmentResponse:
    """
    Grants or deducts credits for a user with audit logging and user notification.
    """
    if amount == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credit adjustment amount cannot be 0.",
        )

    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    previous_credits = user.credits or 0
    new_credits = previous_credits + amount
    if new_credits < 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot deduct {abs(amount):,} credits. User currently only has {previous_credits:,} credits.",
        )

    user.credits = new_credits

    # Record security audit log
    event_type = "ADMIN_CREDIT_GRANTED" if amount > 0 else "ADMIN_CREDIT_DEDUCTED"
    db.add(SecurityAuditLog(
        user_email=user.email,
        event_type=event_type,
        ip_address=None,
        user_agent=f"Admin:{admin_user.email}|Delta:{amount:+d}|Reason:{reason}",
    ))
    db.add(SecurityAuditLog(
        user_email=admin_user.email,
        event_type=f"ADMIN_PERFORMED_{event_type}",
        ip_address=None,
        user_agent=f"Target:{user.email}|Delta:{amount:+d}|Reason:{reason}",
    ))

    # Send in-app notification to target user
    action_str = "added to" if amount > 0 else "deducted from"
    notif = Notification(
        id=uuid.uuid4(),
        type=NotificationType.GENERAL,
        status=NotificationStatus.PENDING,
        title=f"Credits Adjusted: {amount:+d} Credits",
        message=f"{abs(amount):,} credits have been {action_str} your account by Learny Labs Admin. Note: {reason}. New balance: {new_credits:,} credits.",
        sender_user_id=admin_user.id,
        recipient_user_id=user.id,
        is_from_admin=True,
        is_broadcast=False,
        data={
            "delta": amount,
            "previous_credits": previous_credits,
            "new_credits": new_credits,
            "reason": reason,
            "admin_email": admin_user.email,
        },
    )
    db.add(notif)

    await db.commit()
    await db.refresh(user)

    logger.info(
        f"[Admin Credits] Admin {admin_user.email} adjusted user {user.email} by {amount:+d} credits. "
        f"New balance: {new_credits}. Reason: {reason}."
    )

    return AdminCreditAdjustmentResponse(
        user_id=user.id,
        user_email=user.email,
        amount_adjusted=amount,
        previous_credits=previous_credits,
        new_credits=new_credits,
        reason=reason,
        adjusted_by=admin_user.email,
        timestamp=datetime.now(timezone.utc),
    )


async def admin_move_user_credits(
    db: AsyncSession,
    admin_user: User,
    from_user_id: uuid.UUID,
    to_user_id: uuid.UUID,
    credits: int,
    reason: str,
) -> AdminMoveCreditsResponse:
    """
    Transfers credits from one user to another under admin authority.
    Atomically updates both user balances, writes CreditTransfer, SecurityAuditLog, and Notification.
    """
    if credits <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credits to transfer must be greater than 0.",
        )
    if from_user_id == to_user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Source and destination user cannot be the same.",
        )

    from_user = await db.get(User, from_user_id)
    to_user = await db.get(User, to_user_id)
    if not from_user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source user not found.")
    if not to_user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Destination user not found.")

    from_balance = from_user.credits or 0
    if from_balance < credits:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Source user {from_user.email} has insufficient credits ({from_balance:,}) to transfer {credits:,}.",
        )


    from_user.credits = from_balance - credits
    to_user.credits = (to_user.credits or 0) + credits

    transfer = CreditTransfer(
        id=uuid.uuid4(),
        sender_id=from_user.id,
        recipient_id=to_user.id,
        credits=credits,
        note=f"[Admin Transfer by {admin_user.email}] {reason}",
    )
    db.add(transfer)

    # Audit logs
    db.add(SecurityAuditLog(
        user_email=from_user.email,
        event_type="ADMIN_CREDIT_MOVED_OUT",
        ip_address=None,
        user_agent=f"MovedBy:{admin_user.email}|To:{to_user.email}|Credits:{credits}|Reason:{reason}",
    ))
    db.add(SecurityAuditLog(
        user_email=to_user.email,
        event_type="ADMIN_CREDIT_MOVED_IN",
        ip_address=None,
        user_agent=f"MovedBy:{admin_user.email}|From:{from_user.email}|Credits:{credits}|Reason:{reason}",
    ))
    db.add(SecurityAuditLog(
        user_email=admin_user.email,
        event_type="ADMIN_MOVED_CREDITS",
        ip_address=None,
        user_agent=f"From:{from_user.email}|To:{to_user.email}|Credits:{credits}|Reason:{reason}",
    ))

    # Notification to recipient
    notif = Notification(
        id=uuid.uuid4(),
        type=NotificationType.GENERAL,
        status=NotificationStatus.PENDING,
        title=f"Received {credits:,} Study Credits (Admin Transfer)",
        message=f"Admin transferred {credits:,} study credits to your account. Note: {reason}.",
        sender_user_id=admin_user.id,
        recipient_user_id=to_user.id,
        is_from_admin=True,
        is_broadcast=False,
        data={
            "credits": credits,
            "from_email": from_user.email,
            "reason": reason,
            "transfer_id": str(transfer.id),
        },
    )
    db.add(notif)

    await db.commit()
    await db.refresh(from_user)
    await db.refresh(to_user)
    await db.refresh(transfer)

    logger.info(
        f"[Admin Move] Admin {admin_user.email} moved {credits} credits from {from_user.email} to {to_user.email}. "
        f"Reason: {reason}."
    )

    return AdminMoveCreditsResponse(
        transfer_id=transfer.id,
        from_user_id=from_user.id,
        from_user_email=from_user.email,
        from_user_remaining_credits=from_user.credits,
        to_user_id=to_user.id,
        to_user_email=to_user.email,
        to_user_new_credits=to_user.credits,
        credits_moved=credits,
        reason=reason,
        moved_by=admin_user.email,
        timestamp=transfer.created_at,
    )


async def get_admin_payment_transactions(
    db: AsyncSession,
    status_filter: Optional[PaymentFilterStatus] = None,
    search: Optional[str] = None,
    user_id: Optional[uuid.UUID] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    page: int = 1,
    limit: int = 20,
) -> Tuple[List[PaymentTransaction], int]:
    """
    Returns paginated payment transactions for the admin panel with optional filtering,
    date ranges, user filtering, and search.
    """
    offset = (page - 1) * limit
    base_query = select(PaymentTransaction)

    if start_date and start_date.tzinfo is None:
        start_date = start_date.replace(tzinfo=timezone.utc)
    if end_date and end_date.tzinfo is None:
        end_date = end_date.replace(tzinfo=timezone.utc)

    if status_filter and status_filter != PaymentFilterStatus.ALL:
        base_query = base_query.where(PaymentTransaction.status == status_filter.value)

    if user_id:
        base_query = base_query.where(PaymentTransaction.user_id == user_id)

    if start_date:
        base_query = base_query.where(PaymentTransaction.created_at >= start_date)

    if end_date:
        base_query = base_query.where(PaymentTransaction.created_at <= end_date)

    if search and search.strip():
        term = f"%{search.strip()}%"
        base_query = base_query.outerjoin(PaymentTransaction.user).where(
            (PaymentTransaction.user_email.ilike(term))
            | (User.email.ilike(term))
            | (PaymentTransaction.external_id.ilike(term))
            | (PaymentTransaction.invoice.ilike(term))
            | (PaymentTransaction.plan_name.ilike(term))
        )

    count_stmt = select(func.count()).select_from(base_query.subquery())
    total_res = await db.execute(count_stmt)
    total = total_res.scalar() or 0

    stmt = (
        base_query.options(selectinload(PaymentTransaction.user))
        .order_by(desc(PaymentTransaction.created_at))
        .offset(offset)
        .limit(limit)
    )
    res = await db.execute(stmt)
    items = list(res.scalars().all())

    for tx in items:
        if not tx.user_email and tx.user and tx.user.email:
            tx.user_email = tx.user.email

    return items, total


async def get_admin_credit_transfers(
    db: AsyncSession,
    search: Optional[str] = None,
    user_id: Optional[uuid.UUID] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    page: int = 1,
    limit: int = 20,
) -> Tuple[List[AdminTransferLogItem], int]:
    """
    Returns paginated peer-to-peer and admin credit transfers with sender and recipient details.
    """
    offset = (page - 1) * limit

    if start_date and start_date.tzinfo is None:
        start_date = start_date.replace(tzinfo=timezone.utc)
    if end_date and end_date.tzinfo is None:
        end_date = end_date.replace(tzinfo=timezone.utc)

    SenderUser = aliased(User)
    RecipientUser = aliased(User)

    base_query = (
        select(CreditTransfer, SenderUser, RecipientUser)
        .join(SenderUser, CreditTransfer.sender_id == SenderUser.id)
        .join(RecipientUser, CreditTransfer.recipient_id == RecipientUser.id)
    )

    if user_id:
        base_query = base_query.where(
            or_(CreditTransfer.sender_id == user_id, CreditTransfer.recipient_id == user_id)
        )

    if start_date:
        base_query = base_query.where(CreditTransfer.created_at >= start_date)

    if end_date:
        base_query = base_query.where(CreditTransfer.created_at <= end_date)

    if search and search.strip():
        term = f"%{search.strip()}%"
        base_query = base_query.where(
            or_(
                SenderUser.email.ilike(term),
                SenderUser.full_name.ilike(term),
                RecipientUser.email.ilike(term),
                RecipientUser.full_name.ilike(term),
                CreditTransfer.note.ilike(term),
            )
        )

    count_stmt = select(func.count()).select_from(base_query.subquery())
    total = (await db.execute(count_stmt)).scalar() or 0

    stmt = base_query.order_by(desc(CreditTransfer.created_at)).offset(offset).limit(limit)
    res = await db.execute(stmt)
    rows = res.all()

    items = [
        AdminTransferLogItem(
            id=transfer.id,
            sender_id=transfer.sender_id,
            sender_email=sender.email,
            sender_name=sender.full_name,
            recipient_id=transfer.recipient_id,
            recipient_email=recipient.email,
            recipient_name=recipient.full_name,
            credits=transfer.credits,
            note=transfer.note,
            created_at=transfer.created_at,
        )
        for transfer, sender, recipient in rows
    ]

    return items, total


async def get_admin_payment_audit_logs(
    db: AsyncSession,
    event_type: Optional[str] = None,
    search: Optional[str] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    page: int = 1,
    limit: int = 50,
) -> Tuple[List[SecurityAuditLog], int]:
    """
    Returns paginated security audit log entries related to payments, refunds, and credit operations.
    """
    offset = (page - 1) * limit

    if start_date and start_date.tzinfo is None:
        start_date = start_date.replace(tzinfo=timezone.utc)
    if end_date and end_date.tzinfo is None:
        end_date = end_date.replace(tzinfo=timezone.utc)

    base_query = select(SecurityAuditLog)

    if event_type and event_type.strip():
        base_query = base_query.where(SecurityAuditLog.event_type == event_type.strip())
    else:
        # Default to payment and credit events
        base_query = base_query.where(
            or_(
                SecurityAuditLog.event_type.like("PAYMENT_%"),
                SecurityAuditLog.event_type.like("CREDIT_%"),
                SecurityAuditLog.event_type.like("ADMIN_%"),
            )
        )

    if start_date:
        base_query = base_query.where(SecurityAuditLog.created_at >= start_date)

    if end_date:
        base_query = base_query.where(SecurityAuditLog.created_at <= end_date)

    if search and search.strip():
        term = f"%{search.strip()}%"
        base_query = base_query.where(
            or_(
                SecurityAuditLog.user_email.ilike(term),
                SecurityAuditLog.ip_address.ilike(term),
                SecurityAuditLog.user_agent.ilike(term),
            )
        )

    count_stmt = select(func.count()).select_from(base_query.subquery())
    total = (await db.execute(count_stmt)).scalar() or 0

    stmt = base_query.order_by(desc(SecurityAuditLog.created_at)).offset(offset).limit(limit)
    res = await db.execute(stmt)
    items = list(res.scalars().all())

    return items, total

