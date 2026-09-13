import uuid
import logging
from typing import cast
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.models.project_document import ProjectDocument
from app.models.session import Session as SessionModel
from app.models.session_image import SessionImage
from app.models.organization import Organization
from app.models.notification import Notification
from app.shared.services.cloudflare_service import delete_file_from_r2
from app.shared.services.cache_service import cache_service

logger = logging.getLogger("learny.storage_cleanup")


async def purge_session_storage_assets(db: AsyncSession, session_id: uuid.UUID) -> int:
    """
    Purges all Cloudflare R2 assets associated with a session (e.g. AI-generated blackboard images).
    Must be called before session deletion or CASCADE removal.
    """
    purged_count = 0
    try:
        res = await db.execute(
            select(SessionImage).where(SessionImage.session_id == session_id)
        )
        images = res.scalars().all()
        for img in images:
            if img.image_url:
                try:
                    await delete_file_from_r2(cast(str, img.image_url))
                    purged_count += 1
                except Exception as r2_err:
                    logger.warning(f"[purge_session_storage_assets] Failed to delete image {img.image_url} from R2: {r2_err}")
    except Exception as e:
        logger.error(f"[purge_session_storage_assets] Error scanning images for session {session_id}: {e}")

    return purged_count


async def purge_user_storage_assets(db: AsyncSession, user_id: uuid.UUID, purge_org_logo: bool = True) -> dict:
    """
    Comprehensive GDPR/Right-to-Erasure asset cleaner.
    Purges all user-uploaded project documents, session images, and organization logos from Cloudflare R2 and cache.
    Works identically for self-service user deletion and administrative user/student deletion.
    """
    stats = {"documents_purged": 0, "images_purged": 0, "logos_purged": 0}

    try:
        # 1. Purge all uploaded documents from Cloudflare R2 & Redis cache
        res_docs = await db.execute(
            select(ProjectDocument).where(ProjectDocument.user_id == user_id)
        )
        docs = res_docs.scalars().all()
        for doc in docs:
            if doc.file_path:
                try:
                    await delete_file_from_r2(str(doc.file_path))
                    await cache_service.delete_document(str(doc.file_path))
                    stats["documents_purged"] += 1
                except Exception as r2_doc_err:
                    logger.warning(f"[purge_user_storage_assets] Failed to delete R2 doc {doc.file_path}: {r2_doc_err}")

        # 2. Purge all session images from Cloudflare R2
        res_sessions = await db.execute(
            select(SessionModel.id).where(SessionModel.user_id == user_id)
        )
        user_session_ids = res_sessions.scalars().all()
        if user_session_ids:
            res_imgs = await db.execute(
                select(SessionImage).where(SessionImage.session_id.in_(user_session_ids))
            )
            imgs = res_imgs.scalars().all()
            for img in imgs:
                if img.image_url:
                    try:
                        await delete_file_from_r2(str(img.image_url))
                        stats["images_purged"] += 1
                    except Exception as r2_img_err:
                        logger.warning(f"[purge_user_storage_assets] Failed to delete R2 image {img.image_url}: {r2_img_err}")

        # 3. If user owns an organization with a logo, purge logo if requested
        if purge_org_logo:
            res_org = await db.execute(
                select(Organization).where(Organization.user_id == user_id)
            )
            org = res_org.scalars().first()
            if org and org.logo_url:
                try:
                    await delete_file_from_r2(str(org.logo_url))
                    stats["logos_purged"] += 1
                except Exception as r2_logo_err:
                    logger.warning(f"[purge_user_storage_assets] Failed to delete R2 org logo {org.logo_url}: {r2_logo_err}")

    except Exception as e:
        logger.error(f"[purge_user_storage_assets] Error purging storage assets for user {user_id}: {e}")

    return stats


async def purge_notification_storage_assets(db: AsyncSession, notification_id: uuid.UUID) -> int:
    """
    Purges any Cloudflare R2 attachments linked to a notification or its reply chain.
    """
    purged_count = 0
    try:
        # Check parent notification and any replies
        res = await db.execute(
            select(Notification).where(
                (Notification.id == notification_id) | (Notification.parent_id == notification_id)
            )
        )
        notifications = res.scalars().all()
        for n in notifications:
            if n.data and isinstance(n.data, dict):
                attachment_url = n.data.get("attachment_url")
                if attachment_url and isinstance(attachment_url, str):
                    try:
                        await delete_file_from_r2(attachment_url)
                        purged_count += 1
                    except Exception as r2_err:
                        logger.warning(f"[purge_notification_storage_assets] Failed to delete attachment {attachment_url}: {r2_err}")
    except Exception as e:
        logger.error(f"[purge_notification_storage_assets] Error scanning attachments for notification {notification_id}: {e}")

    return purged_count
