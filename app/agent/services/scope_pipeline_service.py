from typing import Optional, Any

class ScopePipelineService:
    @staticmethod
    def build_scope_prompt(project: Any) -> str:
        """
        Builds the metadata context prompt for the AI tutor using scope fields stored on the project.
        """
        subject_val = getattr(project, 'subject', None) if project else None
        
        grade = getattr(project, 'grade_level', None) if project else None
        grade_val = grade.value if hasattr(grade, 'value') else grade
        
        curriculum = getattr(project, 'curriculum', None) if project else None
        curriculum_val = curriculum.value if hasattr(curriculum, 'value') else curriculum
        
        scope_text = f"""SESSION METADATA (FULLY DETERMINED IN DB):
- Subject: {subject_val or 'general'}
- Grade Level: {grade_val or 'general'}
- Curriculum: {curriculum_val or 'general'}"""
        return scope_text

scope_pipeline_service = ScopePipelineService()
