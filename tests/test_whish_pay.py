
import uuid
import pytest
from unittest.mock import patch, AsyncMock, MagicMock
from datetime import datetime, timezone
from sqlalchemy.future import select
from fastapi import HTTPException

from app.db.connection import SessionLocal
from app.models.user import User
from app.models.pricing_plan import PricingPlan
from app.models.payment_transaction import PaymentTransaction
from app.models.credit_transfer import CreditTransfer
from app.models.notification import Notification
from app.models.security_audit import SecurityAuditLog
from app.common.enums import (
    OrgUserRole,
    PaymentStatus,
    PaymentCurrency,
    PaymentProvider,
)
from app.shared.services.credit_transfer_service import (
    search_transfer_recipients,
    execute_credit_transfer,
    get_user_transfer_history,
    get_user_funds_summary,
    MINIMUM_TRANSFER_CREDITS,
)

from app.shared.services.whish_client import (
    WhishPayClient,
    WhishPayClientError,
    whish_client,
)
from app.shared.services.payment_service import (
    initiate_whish_checkout,
    process_whish_callback,
    reconcile_transaction,
    get_user_payment_history,
    refund_payment_transaction,
    get_admin_payment_transactions,
)
from app.core.config import get_settings

settings = get_settings()


# ── 1. Unit Tests for WhishPayClient (USD Only Enforcement) ──

def test_whish_amount_formatting_usd_only():
    """Verify only USD is accepted and formatted per specification (min 1.00 USD)."""
    client = WhishPayClient()

    # Valid USD values
    assert client.format_amount(10.0, PaymentCurrency.USD) == "10.00"
    assert client.format_amount(3.5, PaymentCurrency.USD) == "3.50"
    assert client.format_amount(1.0, PaymentCurrency.USD) == "1.00"

    # Below 1.00 USD rejected
    with pytest.raises(ValueError, match="Minimum Whish Pay payment amount"):
        client.format_amount(0.99, PaymentCurrency.USD)

    # Any non-USD currency (LBP, EUR) is strictly rejected
    with pytest.raises(ValueError, match="Only USD .* payments are supported"):
        client.format_amount(150000.0, "LBP")

    with pytest.raises(ValueError, match="Only USD .* payments are supported"):
        client.format_amount(20.0, "EUR")


def test_whish_client_headers():
    """Verify required authentication and identification headers."""
    client = WhishPayClient()
    headers = client._get_headers()

    assert "channel" in headers
    assert "secret" in headers
    assert "websiteUrl" in headers
    assert "User-Agent" in headers
    assert headers["Content-Type"] == "application/json"


@pytest.mark.asyncio
async def test_whish_client_error_handling():
    """Verify that status: false raises WhishPayClientError with error code."""
    client = WhishPayClient()
    mock_payload = {
        "status": False,
        "code": "collect.wrong_denomination",
        "dialog": {"message": "Denomination not found"},
        "data": None,
    }

    with patch("httpx.AsyncClient.request", new_callable=AsyncMock) as mock_req:
        mock_resp = MagicMock()
        mock_resp.json.return_value = mock_payload
        mock_resp.raise_for_status.return_value = None
        mock_req.return_value = mock_resp

        with pytest.raises(WhishPayClientError) as exc_info:
            await client.get_account_balance(PaymentCurrency.USD)

        assert exc_info.value.code == "collect.wrong_denomination"


# ── 2. Database Integration Tests for Payment Service ──

@pytest.fixture
async def test_user_and_plan():
    """Fixture providing a test user and pricing plan."""
    async with SessionLocal() as db:
        user = User(
            id=uuid.uuid4(),
            email=f"pay_test_{uuid.uuid4().hex[:8]}@test.com",
            role=OrgUserRole.STUDENT,
            credits=0,
            is_active=True,
        )
        plan = PricingPlan(
            id=uuid.uuid4(),
            name="Test Whish Pack",
            credits=500,
            price_usd=8.0,
            category="users",
            is_active=True,
        )
        db.add_all([user, plan])
        await db.commit()
        await db.refresh(user)
        await db.refresh(plan)

        yield user, plan

        # Cleanup
        try:
            from sqlalchemy import delete
            await db.execute(delete(PaymentTransaction).where(PaymentTransaction.user_id == user.id))
            await db.execute(delete(SecurityAuditLog).where(SecurityAuditLog.user_email == user.email))
            await db.execute(delete(User).where(User.id == user.id))
            await db.execute(delete(PricingPlan).where(PricingPlan.id == plan.id))
            await db.commit()
        except Exception:
            await db.rollback()


@pytest.mark.asyncio
async def test_initiate_whish_checkout_saves_audit_log(test_user_and_plan):
    """Verify checkout creates pending transaction, stores IP/User-Agent, and writes audit log."""
    user, plan = test_user_and_plan

    mock_whish_response = {
        "status": True,
        "code": None,
        "data": {
            "collectUrl": "https://whish.money/pay/mock_token_123"
        }
    }

    with patch.object(whish_client, "create_payment", new_callable=AsyncMock) as mock_create:
        mock_create.return_value = mock_whish_response

        async with SessionLocal() as db:
            checkout_res = await initiate_whish_checkout(
                db=db,
                user=user,
                plan_id=plan.id,
                currency=PaymentCurrency.USD,
                ip_address="198.51.100.42",
                user_agent="Mozilla/5.0 TestBrowser",
            )

            assert checkout_res.status == PaymentStatus.PENDING
            assert checkout_res.collect_url == "https://whish.money/pay/mock_token_123"
            assert checkout_res.amount == 8.0
            assert checkout_res.credits == 500

            # Verify transaction columns & audit trail in database
            stmt = select(PaymentTransaction).where(PaymentTransaction.id == checkout_res.transaction_id)
            db_tx = (await db.execute(stmt)).scalars().first()
            assert db_tx is not None
            assert db_tx.user_id == user.id
            assert db_tx.user_email == user.email
            assert db_tx.plan_name == plan.name
            assert db_tx.ip_address == "198.51.100.42"
            assert db_tx.user_agent == "Mozilla/5.0 TestBrowser"
            assert db_tx.status == PaymentStatus.PENDING.value
            assert db_tx.currency == PaymentCurrency.USD.value

            # Check audit_trail JSON array contains initiation event
            assert isinstance(db_tx.audit_trail, list)
            assert len(db_tx.audit_trail) >= 2
            assert db_tx.audit_trail[0]["event"] == "CHECKOUT_INITIATED"
            assert db_tx.audit_trail[0]["amount_usd"] == 8.0

            # Check SecurityAuditLog
            audit_stmt = select(SecurityAuditLog).where(
                SecurityAuditLog.user_email == user.email,
                SecurityAuditLog.event_type == "PAYMENT_INITIATED",
            )
            audit_entry = (await db.execute(audit_stmt)).scalars().first()
            assert audit_entry is not None
            assert audit_entry.ip_address == "198.51.100.42"


@pytest.mark.asyncio
async def test_process_whish_callback_success_records_full_audit(test_user_and_plan):
    """
    Verify successful callback settles transaction, writes audit trail, logs PAYMENT_SUCCESS,
    and awards credits.
    """
    user, plan = test_user_and_plan

    async with SessionLocal() as db:
        external_id = f"LL-{uuid.uuid4().hex[:16]}"
        tx = PaymentTransaction(
            id=uuid.uuid4(),
            user_id=user.id,
            user_email=user.email,
            plan_id=plan.id,
            plan_name=plan.name,
            external_id=external_id,
            provider=PaymentProvider.WHISH.value,
            amount=8.0,
            currency=PaymentCurrency.USD.value,
            status=PaymentStatus.PENDING.value,
            credits=500,
            collect_url="https://whish.money/pay/mock_123",
            audit_trail=[{"event": "CHECKOUT_INITIATED", "timestamp": "2026-09-30T17:00:00Z"}],
        )
        db.add(tx)
        await db.commit()

        # Mock Whish status confirming success
        mock_status = {
            "status": True,
            "code": None,
            "data": {
                "collectStatus": "success",
                "payerPhoneNumber": "96170123456",
            }
        }

        with patch.object(whish_client, "get_payment_status", new_callable=AsyncMock) as mock_get_status:
            mock_get_status.return_value = mock_status

            updated_tx = await process_whish_callback(
                db=db,
                external_id=external_id,
                is_success_callback=True,
                client_ip="52.4.4.47",
                client_user_agent="WhishGateway/v1.4.4",
            )

            assert updated_tx is not None
            assert updated_tx.status == PaymentStatus.SUCCESS.value
            assert updated_tx.settled_at is not None
            assert updated_tx.payer_phone_number == "96170123456"
            assert updated_tx.callback_count == 1

            # Check audit_trail captured callback and settlement
            assert isinstance(updated_tx.audit_trail, list)
            events = [e["event"] for e in updated_tx.audit_trail]
            assert "CALLBACK_RECEIVED" in events
            assert "WHISH_STATUS_CHECKED" in events
            assert "PAYMENT_SETTLED_SUCCESS" in events

            # Check user credits were incremented
            refreshed_user = await db.get(User, user.id)
            assert refreshed_user is not None
            assert refreshed_user.credits == 500

            # Check security audit log
            audit_stmt = select(SecurityAuditLog).where(
                SecurityAuditLog.user_email == user.email,
                SecurityAuditLog.event_type == "PAYMENT_SUCCESS",
            )
            audit_entry = (await db.execute(audit_stmt)).scalars().first()
            assert audit_entry is not None


@pytest.mark.asyncio
async def test_process_whish_callback_failure_records_full_audit(test_user_and_plan):
    """
    Verify failed payment callback saves error code, error message, writes audit trail,
    and logs PAYMENT_FAILED without awarding credits.
    """
    user, plan = test_user_and_plan

    async with SessionLocal() as db:
        external_id = f"LL-{uuid.uuid4().hex[:16]}"
        tx = PaymentTransaction(
            id=uuid.uuid4(),
            user_id=user.id,
            user_email=user.email,
            plan_id=plan.id,
            plan_name=plan.name,
            external_id=external_id,
            provider=PaymentProvider.WHISH.value,
            amount=8.0,
            currency=PaymentCurrency.USD.value,
            status=PaymentStatus.PENDING.value,
            credits=500,
            audit_trail=[],
        )
        db.add(tx)
        await db.commit()

        mock_status = {
            "status": False,
            "code": "collect.expired",
            "dialog": {"message": "Payment link has expired unpaid."},
            "data": {
                "collectStatus": "failed",
                "payerPhoneNumber": None,
            }
        }

        with patch.object(whish_client, "get_payment_status", new_callable=AsyncMock) as mock_get_status:
            mock_get_status.return_value = mock_status

            updated_tx = await process_whish_callback(
                db=db,
                external_id=external_id,
                is_success_callback=False,
                client_ip="52.4.4.47",
                client_user_agent="WhishGateway/v1.4.4",
            )

            assert updated_tx is not None
            assert updated_tx.status == PaymentStatus.FAILED.value
            assert updated_tx.error_code == "collect.expired"
            assert "expired unpaid" in (updated_tx.error_message or "")
            assert updated_tx.settled_at is not None

            # User credits remain 0
            refreshed_user = await db.get(User, user.id)
            assert refreshed_user is not None
            assert refreshed_user.credits == 0

            # Check audit_trail captured failure
            assert isinstance(updated_tx.audit_trail, list)
            events = [e["event"] for e in updated_tx.audit_trail]
            assert "CALLBACK_RECEIVED" in events
            assert "PAYMENT_SETTLED_FAILED" in events

            # Check security audit log
            audit_stmt = select(SecurityAuditLog).where(
                SecurityAuditLog.user_email == user.email,
                SecurityAuditLog.event_type == "PAYMENT_FAILED",
            )
            audit_entry = (await db.execute(audit_stmt)).scalars().first()
            assert audit_entry is not None


@pytest.mark.asyncio
async def test_callback_idempotency_prevents_double_credit(test_user_and_plan):
    """
    Verify that multiple callbacks for the same transaction do not award duplicate credits.
    """
    user, plan = test_user_and_plan

    async with SessionLocal() as db:
        external_id = f"LL-{uuid.uuid4().hex[:16]}"
        tx = PaymentTransaction(
            id=uuid.uuid4(),
            user_id=user.id,
            user_email=user.email,
            plan_id=plan.id,
            external_id=external_id,
            provider=PaymentProvider.WHISH.value,
            amount=8.0,
            currency=PaymentCurrency.USD.value,
            status=PaymentStatus.PENDING.value,
            credits=500,
        )
        db.add(tx)
        await db.commit()

        mock_status = {
            "status": True,
            "code": None,
            "data": {"collectStatus": "success", "payerPhoneNumber": "96170123456"}
        }

        with patch.object(whish_client, "get_payment_status", new_callable=AsyncMock) as mock_get_status:
            mock_get_status.return_value = mock_status

            # First callback
            await process_whish_callback(db=db, external_id=external_id, is_success_callback=True)
            u1 = await db.get(User, user.id)
            assert u1 is not None
            assert u1.credits == 500

            # Replay callback (duplicate)
            await process_whish_callback(db=db, external_id=external_id, is_success_callback=True)
            u2 = await db.get(User, user.id)
            assert u2 is not None
            # Must remain 500, never 1000
            assert u2.credits == 500


@pytest.mark.asyncio
async def test_reconcile_and_refund_flow(test_user_and_plan):
    """
    Verify status reconciliation and refund handling with audit trail.
    """
    user, plan = test_user_and_plan

    async with SessionLocal() as db:
        external_id = f"LL-{uuid.uuid4().hex[:16]}"
        tx = PaymentTransaction(
            id=uuid.uuid4(),
            user_id=user.id,
            user_email=user.email,
            plan_id=plan.id,
            external_id=external_id,
            provider=PaymentProvider.WHISH.value,
            amount=8.0,
            currency=PaymentCurrency.USD.value,
            status=PaymentStatus.SUCCESS.value,
            credits=500,
            audit_trail=[],
        )
        db.add(tx)
        db_user = await db.get(User, user.id)
        assert db_user is not None
        db_user.credits = 500
        await db.commit()

        # 1. Reconcile already successful transaction
        rec = await reconcile_transaction(db=db, transaction_id=tx.id, requesting_user_id=user.id)
        assert rec.status == PaymentStatus.SUCCESS
        assert rec.credits_awarded == 500

        # 2. Refund transaction
        mock_refund_res = {"status": True, "code": None, "retrieved": False, "data": None}
        with patch.object(whish_client, "refund_payment", new_callable=AsyncMock) as mock_refund:
            mock_refund.return_value = mock_refund_res

            ref_res = await refund_payment_transaction(
                db=db, transaction_id=tx.id, refund_reason="User canceled"
            )
            assert ref_res.status == PaymentStatus.REFUNDED

            # Check transaction updated
            await db.refresh(tx)
            assert tx.status == PaymentStatus.REFUNDED.value
            assert tx.refund_reason == "User canceled"
            assert tx.settled_at is not None

            # Check audit event
            assert isinstance(tx.audit_trail, list)
            events = [e["event"] for e in tx.audit_trail]
            assert "PAYMENT_REFUNDED" in events

            # Check credits reversed from user
            await db.refresh(db_user)
            assert db_user.credits == 0


# ── 3. Unit & Integration Tests for Funds and Credit Transfer ──

@pytest.mark.asyncio
async def test_get_user_funds_summary():
    """Verify calculation of user funds, live minutes, MCQ estimates, and spend metrics."""
    async with SessionLocal() as db:
        user = User(
            id=uuid.uuid4(),
            email=f"funds_test_{uuid.uuid4().hex[:8]}@test.com",
            role=OrgUserRole.STUDENT,
            credits=300,
            is_active=True,
        )
        tx = PaymentTransaction(
            id=uuid.uuid4(),
            user_id=user.id,
            user_email=user.email,
            external_id=f"LL-{uuid.uuid4().hex[:12]}",
            provider=PaymentProvider.WHISH.value,
            amount=15.0,
            currency=PaymentCurrency.USD.value,
            status=PaymentStatus.SUCCESS.value,
            credits=300,
        )
        db.add_all([user, tx])
        await db.commit()

        summary = await get_user_funds_summary(db=db, user=user)
        assert summary.credits == 300
        assert "300 Minutes" in summary.session_minutes_estimate
        assert "1,800" in summary.mcq_questions_estimate
        assert "$5.00 USD" in summary.usd_value_estimate
        assert summary.total_spent_usd == 15.0
        assert summary.total_purchases_count == 1

        # Cleanup
        from sqlalchemy import delete
        await db.execute(delete(PaymentTransaction).where(PaymentTransaction.id == tx.id))
        await db.execute(delete(User).where(User.id == user.id))
        await db.commit()


@pytest.mark.asyncio
async def test_search_transfer_recipients():
    """Verify search by ID, email, name, excluding self and inactive users."""
    async with SessionLocal() as db:
        u_self = User(
            id=uuid.uuid4(),
            email="search_self@test.com",
            full_name="Self Searcher",
            role=OrgUserRole.STUDENT,
            is_active=True,
        )
        u_alice = User(
            id=uuid.uuid4(),
            email="alice_search@test.com",
            full_name="Alice Wonder",
            role=OrgUserRole.STUDENT,
            is_active=True,
        )
        u_bob = User(
            id=uuid.uuid4(),
            email="bob_inactive@test.com",
            full_name="Bob Builder",
            role=OrgUserRole.STUDENT,
            is_active=False,  # Inactive
        )
        db.add_all([u_self, u_alice, u_bob])
        await db.commit()

        # 1. Search by name "Alice"
        res_name = await search_transfer_recipients(db=db, current_user_id=u_self.id, query="Alice")
        assert len(res_name) == 1
        assert res_name[0].id == u_alice.id
        assert res_name[0].email == "alice_search@test.com"

        # 2. Search by email "alice_search"
        res_email = await search_transfer_recipients(db=db, current_user_id=u_self.id, query="alice_search")
        assert len(res_email) == 1
        assert res_email[0].id == u_alice.id

        # 3. Search by UUID
        res_uuid = await search_transfer_recipients(db=db, current_user_id=u_self.id, query=str(u_alice.id))
        assert len(res_uuid) == 1
        assert res_uuid[0].id == u_alice.id

        # 4. Search self is excluded
        res_self = await search_transfer_recipients(db=db, current_user_id=u_self.id, query="search_self")
        assert len(res_self) == 0

        # 5. Inactive user is excluded
        res_inactive = await search_transfer_recipients(db=db, current_user_id=u_self.id, query="bob_inactive")
        assert len(res_inactive) == 0

        # Cleanup
        from sqlalchemy import delete
        await db.execute(delete(User).where(User.id.in_([u_self.id, u_alice.id, u_bob.id])))
        await db.commit()


@pytest.mark.asyncio
async def test_execute_credit_transfer_validation():
    """Verify credit transfer validations: minimum 25, self-transfer, and balance checks."""
    async with SessionLocal() as db:
        sender = User(
            id=uuid.uuid4(),
            email=f"sender_{uuid.uuid4().hex[:6]}@test.com",
            role=OrgUserRole.STUDENT,
            credits=50,
            is_active=True,
        )
        recipient = User(
            id=uuid.uuid4(),
            email=f"recipient_{uuid.uuid4().hex[:6]}@test.com",
            role=OrgUserRole.STUDENT,
            credits=10,
            is_active=True,
        )
        db.add_all([sender, recipient])
        await db.commit()

        # 1. Less than 25 credits rejected
        with pytest.raises(HTTPException) as exc_min:
            await execute_credit_transfer(
                db=db, sender=sender, recipient_id=recipient.id, credits=24
            )
        assert exc_min.value.status_code == 400
        assert "Minimum transfer amount is 25" in exc_min.value.detail

        # 2. Self transfer rejected
        with pytest.raises(HTTPException) as exc_self:
            await execute_credit_transfer(
                db=db, sender=sender, recipient_id=sender.id, credits=25
            )
        assert exc_self.value.status_code == 400
        assert "cannot transfer credits to yourself" in exc_self.value.detail

        # 3. Insufficient balance rejected (trying to send 100 with 50 balance)
        with pytest.raises(HTTPException) as exc_bal:
            await execute_credit_transfer(
                db=db, sender=sender, recipient_id=recipient.id, credits=100
            )
        assert exc_bal.value.status_code == 400
        assert "Insufficient funds" in exc_bal.value.detail

        # Cleanup
        from sqlalchemy import delete
        await db.execute(delete(User).where(User.id.in_([sender.id, recipient.id])))
        await db.commit()


@pytest.mark.asyncio
async def test_execute_credit_transfer_success_flow():
    """
    Verify complete transfer flow:
    - Atomically adjusts balances
    - Creates CreditTransfer row with note
    - Creates SecurityAuditLog for both parties
    - Creates in-app Notification for recipient
    - Generates transfer history
    """
    async with SessionLocal() as db:
        sender = User(
            id=uuid.uuid4(),
            email=f"sender_flow_{uuid.uuid4().hex[:6]}@test.com",
            full_name="Transfer Sender",
            role=OrgUserRole.STUDENT,
            credits=100,
            is_active=True,
        )
        recipient = User(
            id=uuid.uuid4(),
            email=f"recip_flow_{uuid.uuid4().hex[:6]}@test.com",
            full_name="Transfer Recipient",
            role=OrgUserRole.STUDENT,
            credits=20,
            is_active=True,
        )
        db.add_all([sender, recipient])
        await db.commit()

        transfer_res = await execute_credit_transfer(
            db=db,
            sender=sender,
            recipient_id=recipient.id,
            credits=35,
            note="Good luck on your exam!",
        )

        assert transfer_res.credits_transferred == 35
        assert transfer_res.sender_remaining_credits == 65
        assert transfer_res.recipient_email == recipient.email
        assert transfer_res.note == "Good luck on your exam!"

        # Verify DB balances
        await db.refresh(sender)
        await db.refresh(recipient)
        assert sender.credits == 65
        assert recipient.credits == 55

        # Verify CreditTransfer record
        stmt_t = select(CreditTransfer).where(CreditTransfer.id == transfer_res.transfer_id)
        saved_transfer = (await db.execute(stmt_t)).scalars().first()
        assert saved_transfer is not None
        assert saved_transfer.sender_id == sender.id
        assert saved_transfer.recipient_id == recipient.id
        assert saved_transfer.credits == 35
        assert saved_transfer.note == "Good luck on your exam!"

        # Verify SecurityAuditLog records
        stmt_audit = select(SecurityAuditLog).where(
            SecurityAuditLog.user_email.in_([sender.email, recipient.email])
        )
        audit_records = (await db.execute(stmt_audit)).scalars().all()
        events = {a.user_email: a.event_type for a in audit_records}
        assert events[sender.email] == "CREDIT_TRANSFER_SENT"
        assert events[recipient.email] == "CREDIT_TRANSFER_RECEIVED"

        # Verify Notification record for recipient
        stmt_notif = select(Notification).where(Notification.recipient_user_id == recipient.id)
        notif = (await db.execute(stmt_notif)).scalars().first()
        assert notif is not None
        assert "Received 35 Study Credits!" in notif.title
        assert "Good luck on your exam!" in notif.message
        assert notif.sender_user_id == sender.id

        # Verify transfer history for both sender and recipient
        sender_history = await get_user_transfer_history(db=db, user_id=sender.id)
        assert len(sender_history) == 1
        assert sender_history[0].direction == "sent"
        assert sender_history[0].credits == 35
        assert sender_history[0].other_user_email == recipient.email

        recip_history = await get_user_transfer_history(db=db, user_id=recipient.id)
        assert len(recip_history) == 1
        assert recip_history[0].direction == "received"
        assert recip_history[0].credits == 35
        assert recip_history[0].other_user_email == sender.email

        # Cleanup
        from sqlalchemy import delete
        await db.execute(delete(CreditTransfer).where(CreditTransfer.id == transfer_res.transfer_id))
        await db.execute(delete(Notification).where(Notification.id == notif.id))
        await db.execute(delete(SecurityAuditLog).where(SecurityAuditLog.user_email.in_([sender.email, recipient.email])))
        await db.execute(delete(User).where(User.id.in_([sender.id, recipient.id])))
        await db.commit()


@pytest.mark.asyncio
async def test_successful_payment_dispatches_receipt_email(test_user_and_plan):
    """
    Verify that upon successful payment settlement, send_payment_receipt_email
    is called with the ticket number, package name, credits, and USD amount.
    """
    user, plan = test_user_and_plan

    async with SessionLocal() as db:
        external_id = f"LL-RECEIPT-{uuid.uuid4().hex[:8]}"
        tx = PaymentTransaction(
            id=uuid.uuid4(),
            user_id=user.id,
            user_email=user.email,
            plan_id=plan.id,
            plan_name=plan.name,
            external_id=external_id,
            provider=PaymentProvider.WHISH.value,
            amount=8.0,
            currency=PaymentCurrency.USD.value,
            status=PaymentStatus.PENDING.value,
            credits=500,
            audit_trail=[],
        )
        db.add(tx)
        await db.commit()

        mock_status = {
            "status": True,
            "code": None,
            "data": {
                "collectStatus": "success",
                "payerPhoneNumber": "96170123456",
            }
        }

        with patch.object(whish_client, "get_payment_status", new_callable=AsyncMock) as mock_get_status, \
             patch("app.shared.services.email_service.send_payment_receipt_email", new_callable=AsyncMock) as mock_email:
            mock_get_status.return_value = mock_status

            await process_whish_callback(
                db=db,
                external_id=external_id,
                is_success_callback=True,
            )

            # Assert email service was triggered
            mock_email.assert_called_once()
            call_kwargs = mock_email.call_args.kwargs
            assert call_kwargs["to_email"] == user.email
            assert call_kwargs["ticket_number"] == external_id
            assert call_kwargs["plan_name"] == plan.name
            assert call_kwargs["credits"] == 500
            assert call_kwargs["amount_usd"] == 8.0


@pytest.mark.asyncio
async def test_payments_endpoints_e2e():
    """Verify HTTP endpoints for funds, recipient search, transfer, and history."""
    from app.main import app
    from app.security.dependencies import get_current_user
    import httpx

    async with SessionLocal() as db:
        user_a = User(
            id=uuid.uuid4(),
            email=f"e2e_a_{uuid.uuid4().hex[:6]}@test.com",
            full_name="Sender Alpha",
            role=OrgUserRole.STUDENT,
            credits=150,
            is_active=True,
        )
        user_b = User(
            id=uuid.uuid4(),
            email=f"e2e_b_{uuid.uuid4().hex[:6]}@test.com",
            full_name="Recipient Beta",
            role=OrgUserRole.STUDENT,
            credits=20,
            is_active=True,
        )
        db.add_all([user_a, user_b])
        await db.commit()

        # Override dependency to act as user_a
        app.dependency_overrides[get_current_user] = lambda: user_a

        try:
            transport = httpx.ASGITransport(app=app)
            headers = {"X-Requested-With": "XMLHttpRequest"}
            async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=headers) as client:
                # 1. GET /api/v1/payments/funds
                res_funds = await client.get("/api/v1/payments/funds")
                assert res_funds.status_code == 200
                data_funds = res_funds.json()
                assert data_funds["credits"] == 150
                assert "150 Minutes" in data_funds["session_minutes_estimate"]

                # 2. GET /api/v1/payments/transfer/search-users?q=Beta
                res_search = await client.get("/api/v1/payments/transfer/search-users", params={"q": "Beta"})
                assert res_search.status_code == 200
                data_search = res_search.json()
                assert len(data_search) == 1
                assert data_search[0]["id"] == str(user_b.id)

                # 3. POST /api/v1/payments/transfer with < 25 credits -> 422
                res_low = await client.post(
                    "/api/v1/payments/transfer",
                    json={"recipient_id": str(user_b.id), "credits": 24},
                )
                assert res_low.status_code == 422

                # 4. POST /api/v1/payments/transfer with 50 credits -> 201
                res_transfer = await client.post(
                    "/api/v1/payments/transfer",
                    json={
                        "recipient_id": str(user_b.id),
                        "credits": 50,
                        "note": "Here are 50 credits for your project!",
                    },
                )
                assert res_transfer.status_code == 201
                data_transfer = res_transfer.json()
                assert data_transfer["credits_transferred"] == 50
                assert data_transfer["sender_remaining_credits"] == 100

                # 5. GET /api/v1/payments/transfer/history -> 200
                res_hist = await client.get("/api/v1/payments/transfer/history")
                assert res_hist.status_code == 200
                data_hist = res_hist.json()
                assert len(data_hist) >= 1
                assert data_hist[0]["direction"] == "sent"
                assert data_hist[0]["credits"] == 50

        finally:
            app.dependency_overrides.pop(get_current_user, None)
            from sqlalchemy import delete
            await db.execute(delete(CreditTransfer).where(CreditTransfer.sender_id == user_a.id))
            await db.execute(delete(Notification).where(Notification.recipient_user_id == user_b.id))
            await db.execute(delete(SecurityAuditLog).where(SecurityAuditLog.user_email.in_([user_a.email, user_b.email])))
            await db.execute(delete(User).where(User.id.in_([user_a.id, user_b.id])))
            await db.commit()


# ── 4. Security & Idempotency Key Tests ──

@pytest.mark.asyncio
async def test_checkout_idempotency_prevents_duplicate_charge(test_user_and_plan):
    """
    Verify that repeating checkout with the same Idempotency-Key returns the cached
    session, does not call Whish API again, and does not create duplicate DB rows.
    """
    user, plan = test_user_and_plan
    idempotency_key = f"idem-checkout-{uuid.uuid4().hex[:12]}"

    mock_whish_response = {
        "status": True,
        "code": None,
        "data": {
            "collectUrl": "https://whish.money/pay/idempotent_session_999"
        }
    }

    with patch.object(whish_client, "create_payment", new_callable=AsyncMock) as mock_create:
        mock_create.return_value = mock_whish_response

        async with SessionLocal() as db:
            # 1. Initial checkout request
            res1 = await initiate_whish_checkout(
                db=db,
                user=user,
                plan_id=plan.id,
                currency=PaymentCurrency.USD,
                idempotency_key=idempotency_key,
            )
            assert res1.collect_url == "https://whish.money/pay/idempotent_session_999"
            assert mock_create.call_count == 1

            # 2. Replay same checkout request (e.g. user double-clicked Pay button)
            res2 = await initiate_whish_checkout(
                db=db,
                user=user,
                plan_id=plan.id,
                currency=PaymentCurrency.USD,
                idempotency_key=idempotency_key,
            )

            # Whish API must NOT be called a second time
            assert mock_create.call_count == 1

            # Responses must match exactly
            assert res2.transaction_id == res1.transaction_id
            assert res2.external_id == res1.external_id
            assert res2.collect_url == res1.collect_url

            # Exactly 1 transaction exists in DB for this idempotency key
            stmt = select(PaymentTransaction).where(PaymentTransaction.idempotency_key == idempotency_key)
            txs = (await db.execute(stmt)).scalars().all()
            assert len(txs) == 1


@pytest.mark.asyncio
async def test_credit_transfer_idempotency_prevents_double_deduction():
    """
    Verify that replaying a credit transfer with the same Idempotency-Key
    does NOT deduct credits twice, does not create duplicate rows, and returns cached result.
    """
    async with SessionLocal() as db:
        sender = User(
            id=uuid.uuid4(),
            email=f"idem_sender_{uuid.uuid4().hex[:6]}@test.com",
            role=OrgUserRole.STUDENT,
            credits=100,
            is_active=True,
        )
        recipient = User(
            id=uuid.uuid4(),
            email=f"idem_recip_{uuid.uuid4().hex[:6]}@test.com",
            role=OrgUserRole.STUDENT,
            credits=20,
            is_active=True,
        )
        db.add_all([sender, recipient])
        await db.commit()

        transfer_key = f"idem-xfer-{uuid.uuid4().hex[:12]}"

        # 1. Initial transfer: 40 credits
        t1 = await execute_credit_transfer(
            db=db,
            sender=sender,
            recipient_id=recipient.id,
            credits=40,
            note="Project grant",
            idempotency_key=transfer_key,
        )
        assert t1.credits_transferred == 40
        assert t1.sender_remaining_credits == 60

        # Check balances in DB
        await db.refresh(sender)
        await db.refresh(recipient)
        assert sender.credits == 60
        assert recipient.credits == 60

        # 2. Replay transfer with exact same idempotency key (simulating double click)
        t2 = await execute_credit_transfer(
            db=db,
            sender=sender,
            recipient_id=recipient.id,
            credits=40,
            note="Project grant",
            idempotency_key=transfer_key,
        )

        # Balances must NOT be deducted again! Sender stays at 60, recipient stays at 60!
        await db.refresh(sender)
        await db.refresh(recipient)
        assert sender.credits == 60, "Balance was double-deducted!"
        assert recipient.credits == 60, "Recipient received duplicate credits!"
        assert t2.transfer_id == t1.transfer_id

        # Exactly 1 transfer record in DB
        stmt = select(CreditTransfer).where(CreditTransfer.idempotency_key == transfer_key)
        transfers = (await db.execute(stmt)).scalars().all()
        assert len(transfers) == 1

        # Cleanup
        from sqlalchemy import delete
        await db.execute(delete(CreditTransfer).where(CreditTransfer.id == t1.transfer_id))
        await db.execute(delete(Notification).where(Notification.recipient_user_id == recipient.id))
        await db.execute(delete(SecurityAuditLog).where(SecurityAuditLog.user_email.in_([sender.email, recipient.email])))
        await db.execute(delete(User).where(User.id.in_([sender.id, recipient.id])))
        await db.commit()


@pytest.mark.asyncio
async def test_transfer_security_bounds_and_xss_sanitization():
    """Verify max transfer bounds (1,000,000) and HTML/XSS sanitization on transfer notes."""
    async with SessionLocal() as db:
        sender = User(
            id=uuid.uuid4(),
            email=f"bound_s_{uuid.uuid4().hex[:6]}@test.com",
            role=OrgUserRole.STUDENT,
            credits=2_000_000,
            is_active=True,
        )
        recipient = User(
            id=uuid.uuid4(),
            email=f"bound_r_{uuid.uuid4().hex[:6]}@test.com",
            role=OrgUserRole.STUDENT,
            credits=0,
            is_active=True,
        )
        db.add_all([sender, recipient])
        await db.commit()

        # 1. Transfer exceeding 1,000,000 is rejected
        with pytest.raises(HTTPException) as exc_max:
            await execute_credit_transfer(
                db=db,
                sender=sender,
                recipient_id=recipient.id,
                credits=1_000_001,
            )
        assert exc_max.value.status_code == 400
        assert "Maximum transfer amount" in exc_max.value.detail

        # 2. XSS note is sanitized
        res = await execute_credit_transfer(
            db=db,
            sender=sender,
            recipient_id=recipient.id,
            credits=50,
            note="<script>alert('xss')</script>Hello",
        )
        assert res.note is not None
        assert "<script>" not in res.note
        assert "&lt;script&gt;" in res.note

        # Cleanup
        from sqlalchemy import delete
        await db.execute(delete(CreditTransfer).where(CreditTransfer.id == res.transfer_id))
        await db.execute(delete(Notification).where(Notification.recipient_user_id == recipient.id))
        await db.execute(delete(SecurityAuditLog).where(SecurityAuditLog.user_email.in_([sender.email, recipient.email])))
        await db.execute(delete(User).where(User.id.in_([sender.id, recipient.id])))
        await db.commit()


# ── 7. Callback Source IP Whitelist Unit Tests ──

def test_whish_callback_ip_allowlist():
    from app.api.v1.routes.payments import _verify_whish_callback_ip
    from starlette.requests import Request

    # 1. Allowed sandbox Whish IP
    scope_valid = {
        "type": "http",
        "client": ("52.4.4.47", 12345),
        "headers": [],
    }
    req_valid = Request(scope_valid)
    _verify_whish_callback_ip(req_valid)  # Should not raise

    # 2. Blocked unknown IP
    scope_blocked = {
        "type": "http",
        "client": ("99.88.77.66", 12345),
        "headers": [],
    }
    req_blocked = Request(scope_blocked)
    with pytest.raises(HTTPException) as exc_info:
        _verify_whish_callback_ip(req_blocked)
    assert exc_info.value.status_code == 403
    assert "Callback source IP not authorized" in exc_info.value.detail

    # 3. Allowed via X-Forwarded-For
    scope_forwarded = {
        "type": "http",
        "client": ("10.0.0.1", 12345),
        "headers": [(b"x-forwarded-for", b"52.4.4.47, 10.0.0.1")],
    }
    req_forwarded = Request(scope_forwarded)
    _verify_whish_callback_ip(req_forwarded)  # Should not raise


# ── 8. URL Sanitization Unit Tests (Prevent Whish 403 Forbidden) ──

@pytest.mark.asyncio
async def test_whish_checkout_sanitizes_localhost_redirect_urls(test_user_and_plan):
    """
    Whish API rejects any callback/redirect containing localhost with HTTP 403.
    Verify initiate_whish_checkout sanitizes localhost URLs before calling Whish.
    """
    user, plan = test_user_and_plan
    mock_resp = {
        "status": True,
        "code": None,
        "data": {"collectUrl": "https://whish.money/pay/mock_token_456"}
    }

    with patch.object(whish_client, "create_payment", new_callable=AsyncMock) as mock_create:
        mock_create.return_value = mock_resp

        async with SessionLocal() as db:
            await initiate_whish_checkout(
                db=db,
                user=user,
                plan_id=plan.id,
                currency=PaymentCurrency.USD,
                custom_redirect_url="http://localhost:3000/pricing?status=success",
            )

            mock_create.assert_called_once()
            call_kwargs = mock_create.call_args.kwargs
            success_redir = call_kwargs["success_redirect_url"]
            failure_redir = call_kwargs["failure_redirect_url"]

            assert "localhost" not in success_redir
            assert success_redir.startswith("https://")
            assert "/sessions" in success_redir
            assert "localhost" not in failure_redir
            assert failure_redir.startswith("https://")
            assert "/payment" in failure_redir or "/sessions" in failure_redir





