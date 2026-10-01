import pytest
import uuid
from datetime import datetime, timedelta, timezone
from app.db.connection import SessionLocal
from app.models.notification import Notification
from app.models.user_notification_state import UserNotificationState
from app.models.user import User
from app.common.enums import NotificationType, NotificationStatus, OrgUserRole
from app.shared.services.notification_service import (
    get_user_inbox,
    get_user_unread_count,
    mark_user_notification_read,
    mark_all_user_notifications_read,
    delete_user_notification,
    cleanup_old_notifications,
    admin_send_message,
)


@pytest.mark.asyncio
async def test_user_inbox_isolation_and_broadcasts():
    """Verify that:
    1. Admin broadcast is visible to both existing and newly signed-up users.
    2. User 1 reading a broadcast does NOT mark it as read for User 2.
    3. User 1 deleting a broadcast does NOT remove it from User 2's inbox.
    4. Old notifications past retention threshold are purged and excluded.
    """
    async with SessionLocal() as db:
        # 1. Create test admin and users
        admin_id = uuid.uuid4()
        user1_id = uuid.uuid4()
        user2_id = uuid.uuid4()

        admin = User(
            id=admin_id,
            email=f"admin_{admin_id.hex[:8]}@test.com",
            role=OrgUserRole.SUPER_ADMIN,
            is_active=True,
        )
        user1 = User(
            id=user1_id,
            email=f"user1_{user1_id.hex[:8]}@test.com",
            role=OrgUserRole.STUDENT,
            is_active=True,
        )
        user2 = User(
            id=user2_id,
            email=f"user2_{user2_id.hex[:8]}@test.com",
            role=OrgUserRole.STUDENT,
            is_active=True,
        )
        db.add_all([admin, user1, user2])
        await db.commit()

        try:
            # 2. Admin creates a broadcast notification
            broadcast = await admin_send_message(
                db=db,
                admin_user_id=admin_id,
                title="System Maintenance Tonight",
                message="Maintenance will occur from 2 AM to 4 AM UTC.",
            )
            assert broadcast.is_broadcast is True

            # 3. Both User 1 and User 2 (representing a new user) see the broadcast unread
            inbox_user1 = await get_user_inbox(db=db, user_id=user1_id)
            inbox_user2 = await get_user_inbox(db=db, user_id=user2_id)

            assert any(item.id == broadcast.id and item.is_read is False for item in inbox_user1.items)
            assert any(item.id == broadcast.id and item.is_read is False for item in inbox_user2.items)

            unread_count_user1 = await get_user_unread_count(db=db, user_id=user1_id)
            unread_count_user2 = await get_user_unread_count(db=db, user_id=user2_id)
            assert unread_count_user1 >= 1
            assert unread_count_user2 >= 1

            # 4. User 1 marks the broadcast as read
            await mark_user_notification_read(db=db, user_id=user1_id, notification_id=broadcast.id)

            # Check User 1: is_read is now True
            inbox_user1_after_read = await get_user_inbox(db=db, user_id=user1_id)
            user1_item = next(item for item in inbox_user1_after_read.items if item.id == broadcast.id)
            assert user1_item.is_read is True

            # Check User 2: is_read MUST STILL BE False!
            inbox_user2_after_read = await get_user_inbox(db=db, user_id=user2_id)
            user2_item = next(item for item in inbox_user2_after_read.items if item.id == broadcast.id)
            assert user2_item.is_read is False

            # 5. User 1 deletes the broadcast from their inbox
            await delete_user_notification(db=db, user_id=user1_id, notification_id=broadcast.id)

            # User 1 no longer sees it
            inbox_user1_after_delete = await get_user_inbox(db=db, user_id=user1_id)
            assert not any(item.id == broadcast.id for item in inbox_user1_after_delete.items)

            # User 2 MUST STILL see it!
            inbox_user2_after_delete = await get_user_inbox(db=db, user_id=user2_id)
            assert any(item.id == broadcast.id for item in inbox_user2_after_delete.items)

            # 6. Test retention policy: Notification older than 30 days
            old_notif = Notification(
                type=NotificationType.GENERAL,
                status=NotificationStatus.RESOLVED,
                title="Very Old Broadcast",
                message="Ancient news",
                sender_user_id=admin_id,
                is_from_admin=True,
                is_broadcast=True,
                created_at=datetime.now(timezone.utc) - timedelta(days=35),
            )
            db.add(old_notif)
            await db.commit()

            # User 2 should NOT see the 35-day-old notification in their active inbox
            inbox_user2_retention = await get_user_inbox(db=db, user_id=user2_id)
            assert not any(item.id == old_notif.id for item in inbox_user2_retention.items)

            # Running cleanup purges old notifications from database
            purged = await cleanup_old_notifications(db=db, retention_days=30)
            assert purged >= 1

        finally:
            # Clean up test rows
            await db.rollback()
            try:
                from sqlalchemy import delete
                await db.execute(delete(UserNotificationState).where(UserNotificationState.user_id.in_([admin_id, user1_id, user2_id])))
                await db.execute(delete(Notification).where(Notification.sender_user_id == admin_id))
                await db.execute(delete(User).where(User.id.in_([admin_id, user1_id, user2_id])))
                await db.commit()
            except Exception:
                pass
