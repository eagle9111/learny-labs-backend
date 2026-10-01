import pytest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

from app.db.connection import SessionLocal
from app.models.security_audit import SecurityAuditLog
from app.models.token_blocklist import TokenBlocklist
from app.models.notification import Notification
from app.models.user_notification_state import UserNotificationState
from app.models.user import User
from app.common.enums import OrgUserRole, NotificationType
from app.shared.services.maintenance_service import (
    cleanup_security_audit_logs,
    cleanup_token_blocklist,
    run_periodic_maintenance,
)
from app.shared.services.storage_cleanup_service import (
    purge_notification_storage_assets,
    purge_session_storage_assets,
    purge_user_storage_assets,
)
from app.shared.services.notification_service import delete_admin_notification


@pytest.mark.asyncio
async def test_cleanup_security_audit_logs():
    """Verify that audit logs older than retention threshold are deleted while recent ones remain."""
    async with SessionLocal() as db:
        old_log = SecurityAuditLog(
            user_email="old_audit@test.com",
            event_type="LOGIN_SUCCESS",
            created_at=datetime.now(timezone.utc) - timedelta(days=95),
        )
        recent_log = SecurityAuditLog(
            user_email="recent_audit@test.com",
            event_type="LOGIN_SUCCESS",
            created_at=datetime.now(timezone.utc) - timedelta(days=5),
        )
        db.add_all([old_log, recent_log])
        await db.commit()

        try:
            purged = await cleanup_security_audit_logs(db, retention_days=90)
            await db.commit()
            assert purged >= 1

            # Check that recent log still exists
            from sqlalchemy import select
            res = await db.execute(select(SecurityAuditLog).where(SecurityAuditLog.id == recent_log.id))
            assert res.scalars().first() is not None

            # Check that old log is deleted
            res_old = await db.execute(select(SecurityAuditLog).where(SecurityAuditLog.id == old_log.id))
            assert res_old.scalars().first() is None
        finally:
            await db.rollback()
            from sqlalchemy import delete
            await db.execute(delete(SecurityAuditLog).where(SecurityAuditLog.user_email.in_(["old_audit@test.com", "recent_audit@test.com"])))
            await db.commit()


@pytest.mark.asyncio
async def test_cleanup_token_blocklist():
    """Verify that expired blocklist entries are pruned."""
    async with SessionLocal() as db:
        old_token = TokenBlocklist(
            jti=f"test_hash_{uuid.uuid4().hex}",
            blocked_at=datetime.now(timezone.utc) - timedelta(days=40),
        )
        db.add(old_token)
        await db.commit()

        try:
            purged = await cleanup_token_blocklist(db)
            await db.commit()
            assert purged >= 1

            from sqlalchemy import select
            res = await db.execute(select(TokenBlocklist).where(TokenBlocklist.id == old_token.id))
            assert res.scalars().first() is None
        finally:
            await db.rollback()


@pytest.mark.asyncio
async def test_run_periodic_maintenance():
    """Verify that run_periodic_maintenance executes successfully and returns summary counts."""
    async with SessionLocal() as db:
        summary = await run_periodic_maintenance(db)
        assert "error" not in summary
        assert "security_audit_logs_purged" in summary
        assert "tokens_purged" in summary
        assert isinstance(summary["security_audit_logs_purged"], int)
        assert isinstance(summary["tokens_purged"], int)



@pytest.mark.asyncio
async def test_purge_notification_storage_assets():
    """Verify that purge_notification_storage_assets calls delete_file_from_r2 for attachment URLs."""
    async with SessionLocal() as db:
        notif = Notification(
            type=NotificationType.SUPPORT_INQUIRY,
            title="Help report",
            message="Please help",
            data={"attachment_url": "https://pub-r2.learny-labs.com/support_reports/test_report.pdf"},
        )
        db.add(notif)
        await db.commit()

        try:
            with patch("app.shared.services.storage_cleanup_service.delete_file_from_r2", new_callable=AsyncMock) as mock_delete:
                deleted_count = await purge_notification_storage_assets(db, notif.id)
                assert deleted_count == 1
                mock_delete.assert_awaited_once_with("https://pub-r2.learny-labs.com/support_reports/test_report.pdf")
        finally:
            from sqlalchemy import delete
            await db.execute(delete(Notification).where(Notification.id == notif.id))
            await db.commit()


@pytest.mark.asyncio
async def test_delete_admin_notification_hard_deletes_and_cascades():
    """Verify that delete_admin_notification permanently removes notification and cascades to user states."""
    async with SessionLocal() as db:
        user_id = uuid.uuid4()
        test_user = User(
            id=user_id,
            email=f"cascade_{user_id.hex[:8]}@test.com",
            role=OrgUserRole.STUDENT,
            is_active=True,
        )
        db.add(test_user)
        await db.commit()

        notif = Notification(
            type=NotificationType.GENERAL,
            title="Broadcast test",
            message="Test message",
            is_broadcast=True,
            is_from_admin=True,
        )
        db.add(notif)
        await db.flush()

        user_state = UserNotificationState(
            user_id=user_id,
            notification_id=notif.id,
            is_read=True,
            is_deleted=False,
        )
        db.add(user_state)
        await db.commit()

        try:
            # Delete via admin service
            await delete_admin_notification(db=db, notification_id=notif.id)

            from sqlalchemy import select
            # Notification must be gone
            res_notif = await db.execute(select(Notification).where(Notification.id == notif.id))
            assert res_notif.scalars().first() is None

            # User state must be cascaded/gone
            res_state = await db.execute(select(UserNotificationState).where(UserNotificationState.id == user_state.id))
            assert res_state.scalars().first() is None
        finally:
            from sqlalchemy import delete
            await db.execute(delete(User).where(User.id == user_id))
            await db.commit()
