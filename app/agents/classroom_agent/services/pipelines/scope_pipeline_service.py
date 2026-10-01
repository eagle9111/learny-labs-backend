from typing import Optional, Any
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import joinedload
from app.models.session import Session as SessionModel

class ScopePipelineService:
    async def get_scope_context(self, db: AsyncSession | None, session_id: str) -> str:
        if not db or not session_id:
            return ""
        try:
            s_uuid = uuid.UUID(session_id)
            res = await db.execute(
                select(SessionModel)
                .options(joinedload(SessionModel.project))
                .filter(SessionModel.id == s_uuid)
            )
            session = res.scalars().first()
            if session and session.project:
                return self.build_scope_prompt(session.project)
            return self.build_scope_prompt(None)
        except Exception:
            return ""

    @staticmethod
    def build_scope_prompt(project: Any) -> str:
        """
        Builds the metadata context prompt for the AI tutor using scope fields stored on the project.
        """
        subject_val = getattr(project, 'subject', None) if project else None
        
        grade = getattr(project, 'grade_level', None) if project else None
        grade_val = getattr(grade, 'value', grade) if grade is not None else None
        
        curriculum = getattr(project, 'curriculum', None) if project else None
        curriculum_val = getattr(curriculum, 'value', curriculum) if curriculum is not None else None
        
        grade_str = str(grade_val or "").lower()
        rigor_note = ""
        if "university" in grade_str or "institute" in grade_str or "college" in grade_str:
            rigor_note = "\nACADEMIC LEVEL: UNIVERSITY. Maintain collegiate-level academic depth. NEVER give elementary-school arithmetic or childish word problems (such as buying shirts, counting change, or single-digit multiplication). Frame problems at authentic university standards."
        elif any(f"grade {i}" in grade_str for i in range(9, 13)) or "high" in grade_str:
            rigor_note = "\nACADEMIC LEVEL: HIGH SCHOOL. Maintain secondary-school curriculum depth. Do not give elementary arithmetic word problems."

        scope_text = f"Subject: {subject_val or 'general'} | Grade Level: {grade_val or 'general'} | Curriculum: {curriculum_val or 'general'}{rigor_note}"
        return scope_text

scope_pipeline_service = ScopePipelineService()
