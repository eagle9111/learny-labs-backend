import re
import uuid
import logging
from typing import List, Optional, Tuple, Dict, Any
from app.models.project_document import ProjectDocument
from app.models.session import Session as SessionModel

logger = logging.getLogger("learny.document_orchestrator")

# Universal Unicode script regexes for script-level matching
ARABIC_REGEX = re.compile(r'[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]')
CJK_REGEX = re.compile(r'[\u4E00-\u9FFF\u3040-\u30FF\uAC00-\uD7AF]')
CYRILLIC_REGEX = re.compile(r'[\u0400-\u04FF]')

class DocumentOrchestratorService:
    """
    Intelligent Related-Context & Document Orchestrator for Multi-Asset Sessions.
    Dynamically aligns student inquiries to the precise study material without hardcoding
    subject branches, paths, or artificial keyword penalties.
    Operates universally across all academic and professional disciplines.
    """

    def classify_document(self, doc: ProjectDocument) -> Dict[str, Any]:
        """
        Dynamically analyzes document metadata, filename tokens, script, and format.
        Derives topical domain directly from document semantics rather than fixed subjects.
        """
        fname = getattr(doc, 'filename', '').strip()
        lower_name = fname.lower()
        ext = lower_name.split('.')[-1] if '.' in lower_name else ''

        is_image = ext in {"png", "jpg", "jpeg", "webp", "gif", "svg"}
        is_pdf = ext == "pdf"

        # Detect Script
        has_arabic_script = bool(ARABIC_REGEX.search(fname)) or any(
            k in lower_name for k in ["arabic", "ar_", "_ar."]
        )
        has_cjk_script = bool(CJK_REGEX.search(fname))
        has_cyrillic_script = bool(CYRILLIC_REGEX.search(fname))

        # Dynamic Topic Extraction from stem (stripping technical extensions and generic noise)
        stem_raw = lower_name.rsplit('.', 1)[0] if '.' in lower_name else lower_name
        clean_stem = re.sub(r'[\._\-]', ' ', stem_raw)
        noise_words = {
            "pdf", "png", "jpg", "jpeg", "webp", "doc", "docx", "file", "document",
            "assignment", "sheet", "page", "pages", "ch", "chapter", "part",
            "v1", "v2", "final", "draft", "copy", "upload"
        }
        topic_tokens = [w for w in clean_stem.split() if len(w) > 2 and w not in noise_words]
        topic_str = " ".join(t.capitalize() for t in topic_tokens) if topic_tokens else ("Visual Sheet" if is_image else "Study Asset")

        format_str = "Image" if is_image else "PDF" if is_pdf else ext.upper()

        return {
            "id": str(doc.id),
            "filename": fname,
            "format": format_str,
            "is_image": is_image,
            "is_pdf": is_pdf,
            "subject": topic_str,
            "topic": topic_str,
            "topic_tokens": topic_tokens,
            "is_arabic": has_arabic_script,
            "has_cjk": has_cjk_script,
            "has_cyrillic": has_cyrillic_script,
        }

    def match_document_to_intent(
        self,
        documents: List[ProjectDocument],
        user_message: str,
        active_doc: Optional[ProjectDocument] = None,
        doc_indices: Optional[Dict[uuid.UUID, Dict[str, Any]]] = None
    ) -> Optional[ProjectDocument]:
        """
        Dynamically matches a student inquiry to the single most relevant document in the session.
        Uses token overlap, script alignment, modality intent, continuity scoring,
        and deep content semantics (problem inventory, summary, domain).
        Completely dynamic and discipline-agnostic.
        """
        if not documents:
            return None

        if len(documents) == 1:
            return documents[0]

        lower_msg = (user_message or "").lower()
        if not lower_msg.strip():
            return active_doc or documents[0]

        scores: Dict[uuid.UUID, float] = {doc.id: 0.0 for doc in documents}
        profiles = {doc.id: self.classify_document(doc) for doc in documents}

        msg_has_arabic = bool(ARABIC_REGEX.search(user_message))
        msg_has_cjk = bool(CJK_REGEX.search(user_message))
        msg_has_cyrillic = bool(CYRILLIC_REGEX.search(user_message))

        query_words = set(re.findall(r'\w+', lower_msg))

        for doc in documents:
            prof = profiles[doc.id]
            doc_fname_lower = prof["filename"].lower()
            score = 0.0

            # 0. Recent upload / shared intent
            if any(w in lower_msg for w in ["shared", "upload", "sent", "attach", "new", "here is", "solve", "شاركت", "رفعت", "أرسلت", "حل"]):
                if prof["is_image"] or any(k in doc_fname_lower for k in ["image", "whatsapp", "img", "scan", "exam", "test", "homework", "problem"]):
                    score += 20.0

            # 1. Exact or partial filename token match in user message
            stem_tokens = prof.get("topic_tokens", [])
            matched_tokens = sum(1 for t in stem_tokens if t in query_words or t in lower_msg)
            score += matched_tokens * 15.0

            if doc_fname_lower in lower_msg:
                score += 30.0

            # 2. Modality Intent (Visual vs Expository Document)
            if prof["is_image"]:
                if any(w in lower_msg for w in ["image", "picture", "photo", "pic", "screenshot", "diagram", "sheet", "figure"]):
                    score += 12.0
                elif any(w in lower_msg for w in ["pdf", "book", "page", "chapter", "reading", "text"]):
                    score -= 8.0
            elif prof["is_pdf"]:
                if any(w in lower_msg for w in ["pdf", "book", "chapter", "document", "pages", "reading", "text"]):
                    score += 12.0
                elif any(w in lower_msg for w in ["image", "photo", "picture", "screenshot"]) and not any(w in lower_msg for w in ["pdf", "book"]):
                    score -= 8.0

            # 3. Dynamic Script Affinity (Language Alignment without hardcoded subject tables)
            if prof["is_arabic"]:
                if msg_has_arabic:
                    score += 18.0
                elif stem_tokens and not matched_tokens:
                    score -= 15.0
            elif msg_has_arabic and not prof["is_arabic"]:
                if not matched_tokens:
                    score -= 15.0

            if prof.get("has_cjk"):
                if msg_has_cjk:
                    score += 18.0
                elif not matched_tokens:
                    score -= 15.0

            if prof.get("has_cyrillic"):
                if msg_has_cyrillic:
                    score += 18.0
                elif not matched_tokens:
                    score -= 15.0

            # 4. Continuity boost for currently active document
            if active_doc and doc.id == active_doc.id:
                score += 3.0

            # 5. Content-Aware Semantics (Problems, Summary, and Subject from Document Index)
            if doc_indices and doc.id in doc_indices:
                d_idx = doc_indices[doc.id]
                idx_summary = str(d_idx.get("summary") or "").lower()
                idx_subject = str(d_idx.get("subject") or d_idx.get("domain") or "").lower()
                idx_problems = d_idx.get("problems", []) or []

                subj_tokens = set(re.findall(r'\w+', idx_subject)) - {"general", "and", "the"}
                matched_subj = sum(1 for st in subj_tokens if st in query_words)
                score += matched_subj * 12.0

                summary_tokens = set(re.findall(r'\w+', idx_summary)) - {"the", "and", "for", "with", "this", "that", "from"}
                matched_sum = sum(1 for sm in summary_tokens if sm in query_words)
                score += matched_sum * 6.0

                for p in idx_problems:
                    p_txt = (str(p.get("text") or "") + " " + str(p.get("label") or "")).lower()
                    p_tokens = set(re.findall(r'\w+', p_txt)) - {"the", "and", "for", "with", "this", "that", "from"}
                    matched_p = sum(1 for pt in p_tokens if pt in query_words)
                    if matched_p >= 2:
                        score += matched_p * 8.0
                        break

            scores[doc.id] = score

        best_doc_id = max(scores, key=lambda k: scores[k])
        best_score = scores[best_doc_id]

        logger.info(f"[DocumentOrchestrator] Match scores for prompt '{user_message[:50]}': {[(profiles[k]['filename'], scores[k]) for k in scores]}")

        if best_score > 5.0:
            for doc in documents:
                if doc.id == best_doc_id:
                    return doc

        return active_doc or documents[0]

    def build_orchestrated_context(
        self,
        session: SessionModel,
        documents: Optional[List[ProjectDocument]] = None,
        active_doc: Optional[ProjectDocument] = None,
        active_page: Optional[int] = None
    ) -> Tuple[str, str]:
        """
        Builds smart, structured document context prompt for the classroom agent.
        Includes domain classification and strict anti-mismatch guidelines.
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
                        f"- [{fmt} | Domain: {subj}] '{fname}' (ID: {d_id})\n"
                        f"  * Available Page Range: Page {p_start} to Page {p_end}.\n"
                        f"  * Page Image URL: /api/v1/documents/{d_id}/pages/{{page_num}}\n"
                        f"  * NOTE: Never display blank or empty front-matter pages (e.g. Page 1 if blank). Only display pages that contain actual content."
                    )
                else:
                    doc_lines.append(
                        f"- [{fmt} | Domain: {subj}] '{fname}' (ID: {d_id}) | Page Image URL: /api/v1/documents/{d_id}/pages/{{page_num}}"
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
                "1. DOMAIN & TOPIC INTEGRITY: When the student asks about a specific topic, task, or document, "
                "you MUST ONLY read and display the matching document. NEVER display or reference an unrelated document.\n"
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
