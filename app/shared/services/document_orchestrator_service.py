import re
import uuid
import logging
from typing import List, Optional, Tuple, Dict, Any
from app.models.project_document import ProjectDocument
from app.models.session import Session as SessionModel

logger = logging.getLogger("learny.document_orchestrator")

# Regex for Arabic Unicode characters
ARABIC_REGEX = re.compile(r'[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]')

class DocumentOrchestratorService:
    """
    Intelligent Document Orchestrator for Multi-Document Projects.
    Prevents cross-subject hallucinations, unrelated document displays on the board,
    and ensures the AI tutor accesses the exact document relevant to the student's request.
    """

    def classify_document(self, doc: ProjectDocument) -> Dict[str, Any]:
        """
        Analyzes document filename and properties to classify format, subject, and language.
        """
        fname = getattr(doc, 'filename', '').strip()
        lower_name = fname.lower()
        ext = lower_name.split('.')[-1] if '.' in lower_name else ''

        is_image = ext in {"png", "jpg", "jpeg", "webp", "gif"}
        is_pdf = ext == "pdf"

        # Detect Arabic language in filename
        is_arabic = bool(ARABIC_REGEX.search(fname)) or any(
            k in lower_name for k in ["arabic", "ar_", "_ar.", "nahw", "sarf", "quran", "tafsir"]
        )

        # Detect Subject
        subject = "General"
        if any(k in lower_name for k in ["math", "calculus", "algebra", "geom", "arith", "equation", "formula", "integral", "matrix", "stats", "worksheet"]):
            subject = "Mathematics"
        elif is_arabic:
            subject = "Arabic Language / Literature"
        elif any(k in lower_name for k in ["physics", "chem", "bio", "science", "circuit", "anatomy"]):
            subject = "Science"
        elif any(k in lower_name for k in ["english", "essay", "literature", "grammar", "reading", "history"]):
            subject = "Humanities"
        elif is_image:
            subject = "Visual Worksheet / Diagram"

        format_str = "Image" if is_image else "PDF" if is_pdf else ext.upper()

        return {
            "id": str(doc.id),
            "filename": fname,
            "format": format_str,
            "is_image": is_image,
            "is_pdf": is_pdf,
            "subject": subject,
            "is_arabic": is_arabic,
        }

    def match_document_to_intent(
        self,
        documents: List[ProjectDocument],
        user_message: str,
        active_doc: Optional[ProjectDocument] = None
    ) -> Optional[ProjectDocument]:
        """
        Matches a student query/message to the single most relevant document in the project.
        Prevents displaying unrelated documents (e.g. Arabic PDF when doing Math on an image).
        """
        if not documents:
            return None

        if len(documents) == 1:
            return documents[0]

        lower_msg = (user_message or "").lower()
        if not lower_msg.strip():
            return active_doc or None

        scores: Dict[uuid.UUID, float] = {doc.id: 0.0 for doc in documents}
        profiles = {doc.id: self.classify_document(doc) for doc in documents}

        msg_has_arabic = bool(ARABIC_REGEX.search(user_message))

        for doc in documents:
            prof = profiles[doc.id]
            doc_fname_lower = prof["filename"].lower()
            score = 0.0

            # 1. Exact or partial filename token match in user message
            clean_stem = re.sub(r'[\._\-]', ' ', doc_fname_lower)
            stem_tokens = [t for t in clean_stem.split() if len(t) > 2 and t not in ["pdf", "png", "jpg", "jpeg", "doc"]]
            matched_tokens = sum(1 for t in stem_tokens if t in lower_msg)
            score += matched_tokens * 15.0

            # 2. Modality Intent ("image", "photo" vs "pdf", "book")
            if prof["is_image"]:
                if any(w in lower_msg for w in ["image", "picture", "photo", "pic", "screenshot", "diagram", "sheet"]):
                    score += 12.0
                elif any(w in lower_msg for w in ["pdf", "book", "page", "chapter"]):
                    score -= 8.0
            elif prof["is_pdf"]:
                if any(w in lower_msg for w in ["pdf", "book", "chapter", "document", "pages"]):
                    score += 12.0
                elif any(w in lower_msg for w in ["image", "photo", "picture", "screenshot"]) and not any(w in lower_msg for w in ["pdf", "book"]):
                    score -= 8.0

            # 3. Subject Intent (Math vs Arabic vs Science)
            is_math_query = any(w in lower_msg for w in ["math", "solve", "calculate", "equation", "algebra", "example", "problem", "formula", "derivative", "integral", "number", "triangle", "graph", "exercise"])
            is_arabic_query = msg_has_arabic or any(w in lower_msg for w in ["arabic", "عربي", "اعراب", "نحو", "صرف", "قصة", "بيت", "شعر"])

            if prof["subject"] == "Mathematics":
                if is_math_query:
                    score += 15.0
                if is_arabic_query:
                    score -= 15.0
            elif prof["subject"] == "Arabic Language / Literature" or prof["is_arabic"]:
                if is_arabic_query:
                    score += 15.0
                if is_math_query:
                    score -= 20.0  # Strongly penalize Arabic PDF for Math questions!

            # 4. Continuity boost for currently active document if consistent
            if active_doc and doc.id == active_doc.id:
                score += 3.0

            scores[doc.id] = score

        # Find best scored document
        best_doc_id = max(scores, key=lambda k: scores[k])
        best_score = scores[best_doc_id]

        logger.info(f"[DocumentOrchestrator] Match scores for prompt '{user_message[:50]}': {[(profiles[k]['filename'], scores[k]) for k in scores]}")

        # Return best match if score indicates clear positive intent
        if best_score > 5.0:
            for doc in documents:
                if doc.id == best_doc_id:
                    return doc

        return active_doc or None

    def build_orchestrated_context(
        self,
        session: SessionModel,
        documents: Optional[List[ProjectDocument]] = None,
        active_doc: Optional[ProjectDocument] = None,
        active_page: Optional[int] = None
    ) -> Tuple[str, str]:
        """
        Builds smart, structured document context prompt for the classroom agent.
        Includes subject classification and strict anti-mismatch guidelines.
        """
        board_history = ""
        if hasattr(session, 'board_notes') and session.board_notes:
            notes_list = [f"Note #{n.note_index}: {n.content}" for n in session.board_notes[-5:]]
            board_history = "\nPREVIOUS BOARD NOTES:\n" + "\n".join(notes_list)

        docs_section = ""
        if documents and len(documents) > 0:
            doc_lines = []
            for d in documents:
                prof = self.classify_document(d)
                fname = prof["filename"]
                d_id = prof["id"]
                fmt = prof["format"]
                subj = prof["subject"]

                range_match = re.search(r'pages?[-_ ]*(\d+)[-_ ]*(\d+)', fname, re.IGNORECASE)
                if range_match:
                    p_start, p_end = range_match.group(1), range_match.group(2)
                    doc_lines.append(
                        f"- [{fmt} | Subject: {subj}] '{fname}' (ID: {d_id})\n"
                        f"  * Available Page Range: Page {p_start} to Page {p_end}.\n"
                        f"  * Page Image URL: /api/v1/documents/{d_id}/pages/{{page_num}}\n"
                        f"  * NOTE: Never display blank or empty front-matter pages (e.g. Page 1 if blank). Only display pages that contain actual content."
                    )
                else:
                    doc_lines.append(
                        f"- [{fmt} | Subject: {subj}] '{fname}' (ID: {d_id}) | Page Image URL: /api/v1/documents/{d_id}/pages/{{page_num}}"
                    )


            docs_list_str = "\n".join(doc_lines)

            active_info = ""
            if active_doc and active_page:
                active_info = (
                    f"\nACTIVE DOCUMENT FOR THIS SESSION:\n"
                    f"- Current Active File: '{active_doc.filename}' (ID: {active_doc.id})\n"
                    f"- Last Open Page: Page {active_page}\n"
                    f"- Next Page to Advance to: Page {active_page + 1}\n"
                )


            multi_doc_guideline = (
                "\nCRITICAL MULTI-DOCUMENT DISCIPLINE:\n"
                "1. SUBJECT MATCHING: When the student asks about a specific topic (e.g. 'solve math problem on image'), "
                "you MUST ONLY read and display the matching document. NEVER display or read an unrelated document (e.g., an Arabic literature book during a Math session).\n"
                "2. INTENTIONAL DISPLAY: NEVER call `manage_board_grid` with an image page unless you have inspected and confirmed it contains the EXACT exercise, diagram, or problem the student asked about.\n"
                "3. CLARIFICATION OVER GUESSING: If the student asks a general question and multiple different documents exist in the project, ask them which document they want to work on before displaying anything on the board."
            )

            docs_section = (
                f"\nATTACHED PROJECT DOCUMENTS:\n{docs_list_str}\n"
                f"{active_info}"
                f"{multi_doc_guideline}"
            )

        return board_history, docs_section

document_orchestrator = DocumentOrchestratorService()
