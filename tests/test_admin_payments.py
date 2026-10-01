import uuid
import pytest
from datetime import datetime, timezone, timedelta
from sqlalchemy.future import select
from fastapi import HTTPException
import httpx

from app.main import app
from app.db.connection import SessionLocal
from app.models.user import User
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
from app.security.dependencies import get_current_user, get_current_admin_user


@pytest.fixture
async def admin_and_test_users():
    """Fixture providing a superadmin and two standard users."""
    async with SessionLocal() as db:
        admin = User(
            id=uuid.uuid4(),
            email=f"admin_{uuid.uuid4().hex[:6]}@learny.test",
            full_name="Super Admin",
            role=OrgUserRole.SUPER_ADMIN,
            credits=5000,
            is_active=True,
        )
        user_alpha = User(
            id=uuid.uuid4(),
            email=f"alpha_{uuid.uuid4().hex[:6]}@learny.test",
            full_name="Alpha Student",
            role=OrgUserRole.STUDENT,
            credits=200,
            is_active=True,
        )
        user_beta = User(
            id=uuid.uuid4(),
            email=f"beta_{uuid.uuid4().hex[:6]}@learny.test",
            full_name="Beta Student",
            role=OrgUserRole.STUDENT,
            credits=50,
            is_active=True,
        )
        db.add_all([admin, user_alpha, user_beta])
        await db.commit()

        yield admin, user_alpha, user_beta

        # Cleanup
        try:
            from sqlalchemy import delete
            uids = [admin.id, user_alpha.id, user_beta.id]
            emails = [admin.email, user_alpha.email, user_beta.email]
            await db.execute(delete(CreditTransfer).where(CreditTransfer.sender_id.in_(uids)))
            await db.execute(delete(CreditTransfer).where(CreditTransfer.recipient_id.in_(uids)))
            await db.execute(delete(PaymentTransaction).where(PaymentTransaction.user_id.in_(uids)))
            await db.execute(delete(Notification).where(Notification.recipient_user_id.in_(uids)))
            await db.execute(delete(SecurityAuditLog).where(SecurityAuditLog.user_email.in_(emails)))
            await db.execute(delete(User).where(User.id.in_(uids)))
            await db.commit()
        except Exception:
            await db.rollback()


@pytest.mark.asyncio
async def test_admin_payment_analytics_with_date_ranges(admin_and_test_users):
    """Verify admin analytics computes money collected, counts, and credit totals with date range."""
    admin, alpha, beta = admin_and_test_users

    now = datetime.now(timezone.utc)
    old_date = now - timedelta(days=60)
    recent_date = now - timedelta(days=5)

    async with SessionLocal() as db:
        # Transaction 1: 60 days ago (20.00 USD, 600 credits)
        tx_old = PaymentTransaction(
            id=uuid.uuid4(),
            user_id=alpha.id,
            user_email=alpha.email,
            external_id=f"LL-OLD-{uuid.uuid4().hex[:8]}",
            provider=PaymentProvider.WHISH.value,
            amount=20.0,
            currency=PaymentCurrency.USD.value,
            status=PaymentStatus.SUCCESS.value,
            credits=600,
            created_at=old_date,
        )
        # Transaction 2: 5 days ago (15.00 USD, 450 credits)
        tx_recent = PaymentTransaction(
            id=uuid.uuid4(),
            user_id=beta.id,
            user_email=beta.email,
            external_id=f"LL-RECENT-{uuid.uuid4().hex[:8]}",
            provider=PaymentProvider.WHISH.value,
            amount=15.0,
            currency=PaymentCurrency.USD.value,
            status=PaymentStatus.SUCCESS.value,
            credits=450,
            created_at=recent_date,
        )
        # Transaction 3: 5 days ago (Failed)
        tx_failed = PaymentTransaction(
            id=uuid.uuid4(),
            user_id=beta.id,
            user_email=beta.email,
            external_id=f"LL-FAIL-{uuid.uuid4().hex[:8]}",
            provider=PaymentProvider.WHISH.value,
            amount=10.0,
            currency=PaymentCurrency.USD.value,
            status=PaymentStatus.FAILED.value,
            credits=300,
            created_at=recent_date,
        )
        db.add_all([tx_old, tx_recent, tx_failed])
        await db.commit()

        app.dependency_overrides[get_current_user] = lambda: admin
        app.dependency_overrides[get_current_admin_user] = lambda: admin

        try:
            transport = httpx.ASGITransport(app=app)
            headers = {"X-Requested-With": "XMLHttpRequest"}
            async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=headers) as client:
                # 1. All-time analytics (no date range)
                res_all = await client.get("/api/v1/admin/payments/analytics")
                assert res_all.status_code == 200
                data_all = res_all.json()
                assert data_all["total_money_collected_usd"] >= 35.0
                assert data_all["successful_transactions_count"] >= 2
                assert data_all["failed_transactions_count"] >= 1
                assert data_all["total_credits_remaining_in_app"] >= 250  # alpha + beta

                # 2. Filtered date range: window around recent_date (5 days ago)
                start_window = (recent_date - timedelta(hours=1)).isoformat()
                end_window = (recent_date + timedelta(hours=1)).isoformat()
                res_filtered = await client.get(
                    "/api/v1/admin/payments/analytics",
                    params={"start_date": start_window, "end_date": end_window},
                )
                assert res_filtered.status_code == 200
                data_filtered = res_filtered.json()
                # Should only include tx_recent (15.00), not tx_old (60 days ago) or today's
                assert data_filtered["total_money_collected_usd"] == 15.0
                assert data_filtered["successful_transactions_count"] == 1
                assert data_filtered["failed_transactions_count"] == 1
                assert data_filtered["total_credits_purchased"] == 450

        finally:
            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_current_admin_user, None)


@pytest.mark.asyncio
async def test_admin_get_users_balances(admin_and_test_users):
    """Verify admin user-balances endpoint returns current balances and search works."""
    admin, alpha, beta = admin_and_test_users

    app.dependency_overrides[get_current_user] = lambda: admin
    app.dependency_overrides[get_current_admin_user] = lambda: admin

    try:
        transport = httpx.ASGITransport(app=app)
        headers = {"X-Requested-With": "XMLHttpRequest"}
        async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=headers) as client:
            # 1. Search for alpha
            res = await client.get("/api/v1/admin/payments/users-balances", params={"search": alpha.email})
            assert res.status_code == 200
            data = res.json()
            assert data["total"] == 1
            item = data["items"][0]
            assert item["email"] == alpha.email
            assert item["credits"] == 200
            assert data["total_credits_remaining_in_app"] >= 250

            # 2. Filter min credits 100
            res_min = await client.get("/api/v1/admin/payments/users-balances", params={"min_credits": 100})
            assert res_min.status_code == 200
            data_min = res_min.json()
            emails = [i["email"] for i in data_min["items"]]
            assert alpha.email in emails
            assert beta.email not in emails  # beta only has 50 credits
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_admin_user, None)


@pytest.mark.asyncio
async def test_admin_adjust_user_credits(admin_and_test_users):
    """Verify admin can add and deduct credits with audit logs and notifications."""
    admin, alpha, beta = admin_and_test_users

    app.dependency_overrides[get_current_user] = lambda: admin
    app.dependency_overrides[get_current_admin_user] = lambda: admin

    try:
        transport = httpx.ASGITransport(app=app)
        headers = {"X-Requested-With": "XMLHttpRequest"}
        async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=headers) as client:
            # 1. Add +150 credits to beta (starting at 50)
            res_add = await client.post(
                f"/api/v1/admin/payments/users/{beta.id}/adjust-credits",
                json={"amount": 150, "reason": "Academic scholarship reward"},
            )
            assert res_add.status_code == 200
            data_add = res_add.json()
            assert data_add["amount_adjusted"] == 150
            assert data_add["previous_credits"] == 50
            assert data_add["new_credits"] == 200

            # Verify in DB
            async with SessionLocal() as db:
                refreshed_beta = await db.get(User, beta.id)
                assert refreshed_beta is not None
                assert refreshed_beta.credits == 200

                # Verify notification was sent
                stmt_notif = select(Notification).where(Notification.recipient_user_id == beta.id)
                notif = (await db.execute(stmt_notif)).scalars().first()
                assert notif is not None
                assert "Scholarship" in notif.message or "scholarship" in notif.message

                # Verify audit log
                stmt_audit = select(SecurityAuditLog).where(
                    SecurityAuditLog.user_email == beta.email,
                    SecurityAuditLog.event_type == "ADMIN_CREDIT_GRANTED",
                )
                audit = (await db.execute(stmt_audit)).scalars().first()
                assert audit is not None

            # 2. Deduct -50 credits from beta
            res_deduct = await client.post(
                f"/api/v1/admin/payments/users/{beta.id}/adjust-credits",
                json={"amount": -50, "reason": "Correction of duplicate grant"},
            )
            assert res_deduct.status_code == 200
            data_deduct = res_deduct.json()
            assert data_deduct["new_credits"] == 150

            # 3. Over-deduct beyond balance (-500 from 150) -> 400 Bad Request
            res_over = await client.post(
                f"/api/v1/admin/payments/users/{beta.id}/adjust-credits",
                json={"amount": -500, "reason": "Illegal excessive deduction"},
            )
            assert res_over.status_code == 400
            assert "Cannot deduct" in res_over.json()["detail"]
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_admin_user, None)


@pytest.mark.asyncio
async def test_admin_move_credits_between_users(admin_and_test_users):
    """Verify admin can move credits from user A to user B with atomic updates."""
    admin, alpha, beta = admin_and_test_users

    app.dependency_overrides[get_current_user] = lambda: admin
    app.dependency_overrides[get_current_admin_user] = lambda: admin

    try:
        transport = httpx.ASGITransport(app=app)
        headers = {"X-Requested-With": "XMLHttpRequest"}
        async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=headers) as client:
            # Move 80 credits from alpha (200) to beta (50)
            res_move = await client.post(
                "/api/v1/admin/payments/move-credits",
                json={
                    "from_user_id": str(alpha.id),
                    "to_user_id": str(beta.id),
                    "credits": 80,
                    "reason": "Department lab reallocation",
                },
            )
            assert res_move.status_code == 200
            data_move = res_move.json()
            assert data_move["credits_moved"] == 80
            assert data_move["from_user_remaining_credits"] == 120
            assert data_move["to_user_new_credits"] == 130

            # Verify in DB
            async with SessionLocal() as db:
                refreshed_a = await db.get(User, alpha.id)
                refreshed_b = await db.get(User, beta.id)
                assert refreshed_a is not None
                assert refreshed_b is not None
                assert refreshed_a.credits == 120
                assert refreshed_b.credits == 130

                # Check CreditTransfer log
                stmt_t = select(CreditTransfer).where(CreditTransfer.id == uuid.UUID(data_move["transfer_id"]))
                tx_record = (await db.execute(stmt_t)).scalars().first()
                assert tx_record is not None
                assert tx_record.credits == 80
                assert "reallocation" in (tx_record.note or "")

            # Insufficient funds move attempt (alpha now has 120, try moving 500)
            res_insufficient = await client.post(
                "/api/v1/admin/payments/move-credits",
                json={
                    "from_user_id": str(alpha.id),
                    "to_user_id": str(beta.id),
                    "credits": 500,
                    "reason": "Excessive move",
                },
            )
            assert res_insufficient.status_code == 400
            assert "insufficient credits" in res_insufficient.json()["detail"]
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_admin_user, None)


@pytest.mark.asyncio
async def test_admin_transfers_and_audit_logs_endpoints(admin_and_test_users):
    """Verify admin transfer logs and security audit logs endpoints."""
    admin, alpha, beta = admin_and_test_users

    async with SessionLocal() as db:
        # Create a transfer
        ct = CreditTransfer(
            id=uuid.uuid4(),
            sender_id=alpha.id,
            recipient_id=beta.id,
            credits=45,
            note="Test transfer query",
        )
        sal = SecurityAuditLog(
            id=uuid.uuid4(),
            user_email=alpha.email,
            event_type="PAYMENT_SUCCESS",
            ip_address="192.168.1.100",
            user_agent="AdminAuditTest",
        )
        db.add_all([ct, sal])
        await db.commit()

        app.dependency_overrides[get_current_user] = lambda: admin
        app.dependency_overrides[get_current_admin_user] = lambda: admin

        try:
            transport = httpx.ASGITransport(app=app)
            headers = {"X-Requested-With": "XMLHttpRequest"}
            async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=headers) as client:
                # 1. GET /api/v1/admin/payments/transfers
                res_transfers = await client.get(
                    "/api/v1/admin/payments/transfers",
                    params={"search": alpha.email},
                )
                assert res_transfers.status_code == 200
                data_t = res_transfers.json()
                assert data_t["total"] >= 1
                assert data_t["items"][0]["credits"] == 45
                assert data_t["items"][0]["sender_email"] == alpha.email

                # 2. GET /api/v1/admin/payments/audit-logs
                res_audit = await client.get(
                    "/api/v1/admin/payments/audit-logs",
                    params={"search": alpha.email},
                )
                assert res_audit.status_code == 200
                data_a = res_audit.json()
                assert data_a["total"] >= 1
                assert any(l["user_email"] == alpha.email for l in data_a["items"])
        finally:
            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_current_admin_user, None)


@pytest.mark.asyncio
async def test_non_admin_forbidden_on_admin_payments(admin_and_test_users):
    """Verify non-admin user receives 403 Forbidden on all admin payments endpoints."""
    admin, alpha, beta = admin_and_test_users

    # Override get_current_user with standard student user
    app.dependency_overrides[get_current_user] = lambda: alpha

    try:
        transport = httpx.ASGITransport(app=app)
        headers = {"X-Requested-With": "XMLHttpRequest"}
        async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=headers) as client:
            res_analytics = await client.get("/api/v1/admin/payments/analytics")
            assert res_analytics.status_code == 403

            res_balances = await client.get("/api/v1/admin/payments/users-balances")
            assert res_balances.status_code == 403

            res_adjust = await client.post(
                f"/api/v1/admin/payments/users/{beta.id}/adjust-credits",
                json={"amount": 10, "reason": "Hacking"},
            )
            assert res_adjust.status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)
