import logging
import json
import uuid
from datetime import datetime, timezone
from typing import Optional, Tuple, Dict, Any, List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import delete, update
from app.models.active_board_item import ActiveBoardItem
from app.models.session_board_history import SessionBoardHistory

logger = logging.getLogger(__name__)

class BoardManagerService:
    async def remove_legacy_placeholders(self, db, session_id):
        """Hide legacy build notices and invented fallback charts on session restore."""
        result = await db.execute(select(ActiveBoardItem).filter(
            ActiveBoardItem.session_id == uuid.UUID(str(session_id)),
            ActiveBoardItem.status == "visible",
            ActiveBoardItem.content_type.in_(["text", "json_chart"]),
        ))
        markers = ("Building interactive simulation & controls in the background",
                   "جاري بناء المحاكاة التفاعلية وضوابط التحكم في الخلفية")
        from app.agents.classroom_agent.services.board_content_normalizer import is_legacy_placeholder_chart
        for item in result.scalars().all():
            if (item.content_type == "json_chart" and is_legacy_placeholder_chart(item.content)) or any(marker in item.content for marker in markers):
                await self.remove_item(db, str(session_id), str(item.id))

    remove_simulation_placeholders = remove_legacy_placeholders

    @staticmethod
    def existing_item_result(item):
        return {"status": "duplicate", "item": {
            "id": str(item.id), "content": item.content,
            "content_type": item.content_type, "priority": item.priority,
            "status": item.status,
        }}

    async def log_history_event(
        self,
        db: AsyncSession,
        session_id: uuid.UUID,
        action: str,
        content_type: str,
        content: str,
        item_id: Optional[str] = None,
        previous_content: Optional[str] = None,
        status: str = "success",
        status_before: Optional[str] = None,
        status_after: Optional[str] = None
    ) -> SessionBoardHistory:
        """
        Logs a board state transition into SessionBoardHistory.
        """
        history_entry = SessionBoardHistory(
            session_id=session_id,
            item_id=item_id,
            action=action,
            content_type=content_type,
            content=content,
            previous_content=previous_content,
            status=status,
            status_before=status_before,
            status_after=status_after
        )
        db.add(history_entry)
        return history_entry
    def calculate_item_grid_weight(self, content_type: str, content: str) -> int:
        """
        Calculates Lego Grid unit weight (1 to 3 units) for a board item based on content type and size.
        """
        c_type = str(content_type).lower()
        c_str = str(content)
        if c_type in ['vocabulary', 'timeline', 'steps', 'concept_map', 'json_table', 'mermaid_diagram', 'json_chart', 'drawing', 'image', 'graph', 'simulation', 'code_node']:
            return 3 if len(c_str) > 300 else 2
        elif c_type in ['text', 'formula']:
            return 2 if len(c_str) > 120 else 1
        return 1

    async def add_item(
        self,
        db: AsyncSession,
        session_id: str,
        content: str,
        content_type: str,
        priority: str,
        max_limit: int = 5,
        max_lego_units: int = 6,
        status: str = "success"
    ) -> Tuple[Dict[str, Any], List[str]]:
        """
        Adds an item to the board (or unhides if previously hidden).
        Enforces Lego Grid capacity by soft-hiding evicted items when total Lego units exceed limit.
        Returns created/restored item dict and list of evicted item IDs.
        """
        if status not in ("working", "success"):
            logger.warning(f"[BoardManager] Refused to save non-working board item (status='{status}')")
            return {"status": "ignored", "reason": "item_not_working"}, []

        if not content or not str(content).strip() or str(content).strip().lower() in ("null", "undefined", "none", "{}", "[]"):
            logger.warning(f"[BoardManager] Discarded empty or null board item content: {repr(content)}")
            return {"status": "ignored", "reason": "empty_content"}, []

        s_uuid = uuid.UUID(session_id)
        
        # 1. Deduplication & Unhide check
        import re

        # Page Number Guard: Ensure requested document page numbers do not exceed document boundaries
        page_bounds_match = re.search(r'/api/v1/documents/([a-f0-9\-]+)/pages/(\d+)', content, re.IGNORECASE)
        if page_bounds_match:
            try:
                from app.models.project_document import ProjectDocument
                raw_doc_id = page_bounds_match.group(1).strip()
                doc_obj = None
                try:
                    doc_uuid = uuid.UUID(raw_doc_id)
                    doc_obj = await db.get(ProjectDocument, doc_uuid)
                except Exception:
                    pass

                # Resilient fallback: auto-repair truncated/mistyped UUID from LLM output
                if not doc_obj and len(raw_doc_id) >= 8:
                    from sqlalchemy import cast as sql_cast, String
                    prefix = raw_doc_id[:8]
                    res = await db.execute(select(ProjectDocument).filter(
                        sql_cast(ProjectDocument.id, String).ilike(f"{prefix}%")
                    ))
                    candidates = res.scalars().all()
                    if candidates:
                        doc_obj = candidates[0]
                        # Replace the broken UUID in the content string with the real UUID
                        content = content.replace(raw_doc_id, str(doc_obj.id))
                        logger.info(f"[BoardManager] Auto-healed corrupted doc UUID '{raw_doc_id}' -> '{doc_obj.id}'")

                if doc_obj:
                    req_p = int(page_bounds_match.group(2))
                    range_match = re.search(r'pages?[-_ ]*(\d+)[-_ ]*(\d+)', doc_obj.filename, re.IGNORECASE)
                    if range_match:
                        max_p = int(range_match.group(2))
                        if req_p > max_p:
                            logger.warning(
                                f"[BoardManager] Requested page {req_p} exceeds max page {max_p} "
                                f"for '{doc_obj.filename}'. Clamping board content to page {max_p}."
                            )
                            content = re.sub(r'/pages/\d+', f'/pages/{max_p}', content)
                            req_p = max_p

            except Exception as pe:
                logger.error(f"[BoardManager] Failed to validate page bounds: {pe}")


        # 1. Deduplication Guard:
        # Check image URL patterns (including relative /api/v1/documents/.../pages/...)
        img_match = re.search(r'(?:https?://[^\s)\]"]+\.(?:png|jpg|jpeg|gif|webp|svg)[^\s)\]"]*|/api/v1/documents/[^\s)\]"]+/pages/\d+)', content, re.IGNORECASE)
        if not img_match:
            img_match = re.search(r'!\[.*?\]\((https?://[^\s)]+|/api/v1/[^\s)]+)\)', content, re.IGNORECASE)

        is_image = content_type == "image" or bool(img_match)

        evicted_ids: list[str] = []

        # A repaired simulation replaces its previous version in persisted board state too.
        if content_type == 'simulation':
            try:
                simulation_title = json.loads(content).get('title', '').strip().casefold()
            except (ValueError, AttributeError, TypeError):
                simulation_title = ''
            if simulation_title:
                current_sims = await db.execute(select(ActiveBoardItem).filter(
                    ActiveBoardItem.session_id == s_uuid,
                    ActiveBoardItem.status == 'visible',
                    ActiveBoardItem.content_type == 'simulation',
                ))
                for old_sim in current_sims.scalars().all():
                    if old_sim.content == content:
                        return self.existing_item_result(old_sim), []
                    try:
                        old_title = json.loads(old_sim.content).get('title', '').strip().casefold()
                    except (ValueError, AttributeError, TypeError):
                        continue
                    if old_title == simulation_title:
                        old_sim.status = 'hidden'
                        evicted_ids.append(str(old_sim.id))
                        await self.log_history_event(db, s_uuid, action='hide', content_type='simulation',
                            content=old_sim.content, item_id=str(old_sim.id), status_before='visible', status_after='hidden')

        if is_image:
            # An educational board should feature at most ONE active visual reference image card at a time.
            # Soft-hide any prior visible image items so duplicates (e.g. whole page + cropped question) do not collide.
            result_existing_imgs = await db.execute(select(ActiveBoardItem).filter(
                ActiveBoardItem.session_id == s_uuid,
                ActiveBoardItem.status == "visible",
                ActiveBoardItem.content_type == "image"
            ))
            for old_img in result_existing_imgs.scalars().all():
                if old_img.content.strip() == content.strip():
                    logger.info("[BoardManager] Ignoring duplicate identical visible image addition")
                    return {"status": "duplicate"}, []
                # Soft-hide prior image card
                old_img.status = "hidden"
                evicted_ids.append(str(old_img.id))
                await self.log_history_event(
                    db, s_uuid, action="hide", content_type="image",
                    content=old_img.content, item_id=str(old_img.id),
                    status_before="visible", status_after="hidden"
                )

        result = await db.execute(select(ActiveBoardItem).filter(
            ActiveBoardItem.session_id == s_uuid,
            ActiveBoardItem.content == content
        ))
        existing = result.scalars().first()
        
        if existing:
            if existing.status == "visible":
                logger.info("[BoardManager] Ignoring duplicate visible item addition")
                return self.existing_item_result(existing), []
            else:
                # Item exists but was hidden -> restore to visible
                existing.status = "visible"
                item_data = {
                    "id": str(existing.id),
                    "content": existing.content,
                    "content_type": existing.content_type,
                    "priority": existing.priority,
                    "status": "visible"
                }
                await self.log_history_event(
                    db, s_uuid, action="restore", content_type=existing.content_type,
                    content=existing.content, item_id=str(existing.id),
                    status_before="hidden", status_after="visible"
                )
                await db.commit()
                return {"status": "added", "item": item_data}, evicted_ids

        # 2. Create new visible item
        new_item = ActiveBoardItem(
            session_id=s_uuid,
            content_type=content_type,
            content=content,
            priority=priority,
            status="visible"
        )
        db.add(new_item)
        await db.flush() # Flush to populate ID
        
        item_id_str = str(new_item.id)
        added_data = {
            "id": item_id_str,
            "content": new_item.content,
            "content_type": new_item.content_type,
            "priority": new_item.priority,
            "status": "visible"
        }

        await self.log_history_event(
            db, s_uuid, action="add", content_type=content_type,
            content=content, item_id=item_id_str,
            status=status,
            status_before="none", status_after="visible"
        )

        page_match = re.search(r'/api/v1/documents/([a-f0-9\-]+)/pages/(\d+)', content, re.IGNORECASE)
        if page_match:
            try:
                from app.shared.services.document_progress_service import document_progress_service
                await document_progress_service.record_active_document_page(
                    db, s_uuid, page_match.group(1), int(page_match.group(2))
                )
            except Exception as pe:
                logger.error(f"[BoardManager] Failed to record active document page: {pe}")

        # 3. Enforce Limits by soft-hiding oldest low-priority items based on Lego Grid weight & item count
        result_visible = await db.execute(select(ActiveBoardItem).filter(
            ActiveBoardItem.session_id == s_uuid,
            ActiveBoardItem.status == "visible"
        ))
        visible_items = list(result_visible.scalars().all())

        total_weight = sum(
            self.calculate_item_grid_weight(item.content_type, item.content)
            for item in visible_items
        )
        visible_count = len(visible_items)

        if total_weight > max_lego_units or visible_count > max_limit:
            priority_map = {"low": 0, "medium": 1, "high": 2}
            sorted_items = sorted(visible_items, key=lambda x: (
                priority_map.get(str(getattr(x, 'priority', 'medium')), 1),
                getattr(x, 'created_at') or datetime.min.replace(tzinfo=timezone.utc)
            ))
            
            for item_to_hide in sorted_items:
                if total_weight <= max_lego_units and visible_count <= max_limit:
                    break
                if str(item_to_hide.id) == added_data["id"]:
                    continue
                
                item_to_hide.status = "hidden"
                e_id = str(item_to_hide.id)
                evicted_ids.append(e_id)
                item_weight = self.calculate_item_grid_weight(item_to_hide.content_type, item_to_hide.content)
                total_weight -= item_weight
                visible_count -= 1
                
                await self.log_history_event(
                    db, s_uuid, action="hide", content_type=item_to_hide.content_type,
                    content=item_to_hide.content, item_id=e_id,
                    status_before="visible", status_after="hidden"
                )
                
        await db.commit()
        return {"status": "added", "item": added_data}, evicted_ids

    async def remove_item(self, db: AsyncSession, session_id: str, item_id: str) -> Optional[Dict[str, Any]]:
        """
        Soft-hides a specific board item by setting status='hidden'.
        Supports both UUID strings and 1-based sequential slot numbers (e.g. '1', '2', '6').
        Returns the hidden item dict if successful, None otherwise.
        """
        s_uuid = uuid.UUID(session_id)
        try:
            item = None
            clean_id = str(item_id).strip()
            if clean_id.isdigit():
                idx = int(clean_id) - 1
                result = await db.execute(select(ActiveBoardItem).filter(
                    ActiveBoardItem.session_id == s_uuid,
                    ActiveBoardItem.status == "visible"
                ).order_by(ActiveBoardItem.created_at.asc()))
                visible_items = list(result.scalars().all())
                if 0 <= idx < len(visible_items):
                    item = visible_items[idx]
            
            if not item:
                i_uuid = uuid.UUID(clean_id)
                result = await db.execute(select(ActiveBoardItem).filter(
                    ActiveBoardItem.session_id == s_uuid,
                    ActiveBoardItem.id == i_uuid
                ))
                item = result.scalars().first()

            if item:
                prev_status = item.status
                item.status = "hidden"
                hidden_data = {
                    "id": str(item.id),
                    "content": item.content,
                    "content_type": item.content_type
                }
                await self.log_history_event(
                    db, s_uuid, action="remove", content_type=item.content_type,
                    content=item.content, item_id=str(item.id),
                    status_before=prev_status, status_after="hidden"
                )
                await db.commit()
                return hidden_data
        except Exception as e:
            logger.warning(f"[BoardManager] Failed to soft-remove item {item_id}: {e}")
        return None

    async def clear_board(self, db: AsyncSession, session_id: str) -> List[Dict[str, Any]]:
        """
        Soft-hides all visible board items for a session.
        Returns list of cleared item dicts.
        """
        s_uuid = uuid.UUID(session_id)
        result = await db.execute(select(ActiveBoardItem).filter(
            ActiveBoardItem.session_id == s_uuid,
            ActiveBoardItem.status == "visible"
        ))
        visible_items = result.scalars().all()
        cleared_items = []
        
        for item in visible_items:
            item.status = "hidden"
            cleared_items.append({
                "id": str(item.id),
                "content": item.content,
                "content_type": item.content_type
            })
            await self.log_history_event(
                db, s_uuid, action="clear", content_type=item.content_type,
                content=item.content, item_id=str(item.id),
                status_before="visible", status_after="hidden"
            )
            
        await db.commit()
        return cleared_items

    async def restore_item(self, db: AsyncSession, session_id: str, item_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """
        Restores a hidden board item by ID or index, or restores the most recently hidden item if item_id is None.
        Returns restored item dict or None.
        """
        s_uuid = uuid.UUID(session_id)
        try:
            item = None
            if item_id:
                clean_id = str(item_id).strip()
                if clean_id.isdigit():
                    idx = int(clean_id) - 1
                    result = await db.execute(select(ActiveBoardItem).filter(
                        ActiveBoardItem.session_id == s_uuid,
                        ActiveBoardItem.status == "hidden"
                    ).order_by(ActiveBoardItem.created_at.asc()))
                    hidden_items = list(result.scalars().all())
                    if 0 <= idx < len(hidden_items):
                        item = hidden_items[idx]

                if not item:
                    i_uuid = uuid.UUID(clean_id)
                    result = await db.execute(select(ActiveBoardItem).filter(
                        ActiveBoardItem.session_id == s_uuid,
                        ActiveBoardItem.id == i_uuid
                    ))
                    item = result.scalars().first()
            else:
                # Pick latest hidden item
                result = await db.execute(select(ActiveBoardItem).filter(
                    ActiveBoardItem.session_id == s_uuid,
                    ActiveBoardItem.status == "hidden"
                ).order_by(ActiveBoardItem.created_at.desc()))
                item = result.scalars().first()

            if item:
                prev_status = item.status
                item.status = "visible"
                restored_data = {
                    "id": str(item.id),
                    "content": item.content,
                    "content_type": item.content_type,
                    "priority": item.priority
                }
                await self.log_history_event(
                    db, s_uuid, action="restore", content_type=item.content_type,
                    content=item.content, item_id=str(item.id),
                    status_before=prev_status, status_after="visible"
                )
                await db.commit()
                return restored_data
        except Exception as e:
            logger.warning(f"[BoardManager] Failed to restore item {item_id}: {e}")
        return None

    async def undo_action(self, db: AsyncSession, session_id: str) -> Optional[Dict[str, Any]]:
        """
        Undoes the most recent board action by inspecting SessionBoardHistory.
        """
        s_uuid = uuid.UUID(session_id)
        try:
            result = await db.execute(select(SessionBoardHistory).filter(
                SessionBoardHistory.session_id == s_uuid,
                SessionBoardHistory.action.in_(["add", "remove", "hide", "restore", "clear"])
            ).order_by(SessionBoardHistory.created_at.desc()))
            last_event = result.scalars().first()

            if not last_event or not last_event.item_id:
                return None

            i_uuid = uuid.UUID(str(last_event.item_id))
            result_item = await db.execute(select(ActiveBoardItem).filter(
                ActiveBoardItem.session_id == s_uuid,
                ActiveBoardItem.id == i_uuid
            ))
            item = result_item.scalars().first()

            if not item:
                return None

            # Reverse status based on last_event
            target_status = "hidden" if last_event.status_after == "visible" else "visible"
            prev_status = item.status
            item.status = target_status

            event_type = "undo_hide" if target_status == "hidden" else "undo_show"
            await self.log_history_event(
                db, s_uuid, action="undo", content_type=item.content_type,
                content=item.content, item_id=str(item.id),
                status_before=prev_status, status_after=target_status
            )
            await db.commit()

            return {
                "id": str(item.id),
                "content": item.content,
                "content_type": item.content_type,
                "priority": item.priority,
                "status": target_status,
                "event_type": event_type
            }
        except Exception as e:
            logger.warning(f"[BoardManager] Failed to execute undo: {e}")
        return None

    async def redo_action(self, db: AsyncSession, session_id: str) -> Optional[Dict[str, Any]]:
        """
        Redoes the last undone board action.
        """
        s_uuid = uuid.UUID(session_id)
        try:
            result = await db.execute(select(SessionBoardHistory).filter(
                SessionBoardHistory.session_id == s_uuid,
                SessionBoardHistory.action == "undo"
            ).order_by(SessionBoardHistory.created_at.desc()))
            last_undo = result.scalars().first()

            if not last_undo or not last_undo.item_id:
                return None

            i_uuid = uuid.UUID(str(last_undo.item_id))
            result_item = await db.execute(select(ActiveBoardItem).filter(
                ActiveBoardItem.session_id == s_uuid,
                ActiveBoardItem.id == i_uuid
            ))
            item = result_item.scalars().first()

            if not item:
                return None

            # Toggle status back
            target_status = "visible" if last_undo.status_after == "hidden" else "hidden"
            prev_status = item.status
            item.status = target_status

            await self.log_history_event(
                db, s_uuid, action="redo", content_type=item.content_type,
                content=item.content, item_id=str(item.id),
                status_before=prev_status, status_after=target_status
            )
            await db.commit()

            return {
                "id": str(item.id),
                "content": item.content,
                "content_type": item.content_type,
                "priority": item.priority,
                "status": target_status
            }
        except Exception as e:
            logger.warning(f"[BoardManager] Failed to execute redo: {e}")
        return None

    async def cleanup_hidden_items(self, db: AsyncSession, session_id: str) -> None:
        """
        Permanently deletes hidden items for a session upon session archive/close.
        """
        s_uuid = uuid.UUID(session_id)
        await db.execute(delete(ActiveBoardItem).filter(
            ActiveBoardItem.session_id == s_uuid,
            ActiveBoardItem.status == "hidden"
        ))
        await db.commit()

board_manager_service = BoardManagerService()
