import uuid
import pytest
from sqlalchemy import select, delete
from app.db.connection import SessionLocal
from app.models.user import User
from app.models.app_review import AppReview
from app.models.user_connector import UserConnector
from app.common.enums import Provider, OrgUserRole
from app.shared.services.auth_service import delete_user_account
from app.shared.services.admin_user_service import delete_admin_user
from app.schemas.auth_schema import DeleteAccountRequest


@pytest.mark.asyncio
async def test_user_with_reviews_can_delete_account():
    async with SessionLocal() as db:
        # 1. Create a user
        unique_email = f"review_user_{uuid.uuid4().hex[:8]}@example.com"
        user = User(
            email=unique_email,
            full_name="Reviewing Student",
            role=OrgUserRole.STUDENT,
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)

        # Add Google connector so confirm_text = 'delete' works
        conn = UserConnector(
            user_id=user.id,
            provider=Provider.GOOGLE,
            provider_id=f"g_{uuid.uuid4().hex[:8]}",
        )
        db.add(conn)

        # 2. Add an AppReview with 5 stars
        review = AppReview(
            user_id=user.id,
            rating=5,
            feedback_text="Amazing blackboard AI tutor!",
        )
        db.add(review)
        await db.commit()
        await db.refresh(review)

        # Verify review exists
        res = await db.execute(select(AppReview).filter(AppReview.user_id == user.id))
        assert len(res.scalars().all()) == 1

        # 3. Call delete_user_account
        req = DeleteAccountRequest(password=None, confirm_text="delete")
        del_res = await delete_user_account(user, req, db)
        assert del_res["message"] == "Account successfully deleted."

        # 4. Verify user and review are both deleted
        res_user = await db.execute(select(User).filter(User.id == user.id))
        assert res_user.scalars().first() is None

        res_review = await db.execute(select(AppReview).filter(AppReview.user_id == user.id))
        assert res_review.scalars().first() is None


@pytest.mark.asyncio
async def test_admin_can_delete_user_with_reviews():
    async with SessionLocal() as db:
        # Create admin
        admin_user = User(
            email=f"admin_{uuid.uuid4().hex[:8]}@example.com",
            full_name="Admin",
            role=OrgUserRole.SUPER_ADMIN,
        )
        db.add(admin_user)

        # Create student with review
        student_user = User(
            email=f"student_{uuid.uuid4().hex[:8]}@example.com",
            full_name="Student",
            role=OrgUserRole.STUDENT,
        )
        db.add(student_user)
        await db.commit()
        await db.refresh(admin_user)
        await db.refresh(student_user)

        review = AppReview(
            user_id=student_user.id,
            rating=4,
            feedback_text="Very good!",
        )
        db.add(review)
        await db.commit()

        # Delete student as admin
        await delete_admin_user(db, student_user.id, admin_user.id)

        # Verify deletion
        res = await db.execute(select(User).filter(User.id == student_user.id))
        assert res.scalars().first() is None

        res_rev = await db.execute(select(AppReview).filter(AppReview.user_id == student_user.id))
        assert res_rev.scalars().first() is None

        # Clean up admin
        await db.execute(delete(User).filter(User.id == admin_user.id))
        await db.commit()
