import asyncio
import hashlib
import json
import logging
import re
import uuid
from typing import Any, Dict, List, Optional
from app.common.enums import (
    DocumentKind,
    TutorOpeningMode,
    StudyMaterialKind,
    TutorInteractionStrategy,
)
from app.models.project_document import ProjectDocument
from app.shared.services.cache_service import cache_service

logger = logging.getLogger("learny.document_index")


def _is_doc_relevant_to_session(
    doc_idx: Dict[str, Any],
    session_goal: Optional[str] = None,
    session_name: Optional[str] = None
) -> bool:
    goal_text = f"{session_goal or ''} {session_name or ''}".strip().lower()
    if not goal_text or goal_text in {"general", "study", "learn", "homework", "session", "lesson", "none", "core principles"}:
        return True

    doc_text = " ".join([
        str(doc_idx.get("filename", "")),
        str(doc_idx.get("subject", "")),
        str(doc_idx.get("domain", "")),
        str(doc_idx.get("summary", "")),
    ]).lower()

    keywords = [w for w in re.findall(r'[a-zA-Z0-9_\u0600-\u06FF]+', goal_text) if len(w) >= 3]
    if not keywords:
        return True

    for kw in keywords:
        if kw in doc_text:
            return True

    domain = str(doc_idx.get("domain", doc_idx.get("subject", ""))).lower()
    physics_terms = {"physics", "quantum", "diffusion", "thermodynamics", "kinematics", "relativity", "nuclear"}
    math_terms = {"math", "mathematics", "calculus", "algebra", "geometry", "trigonometry", "statistics"}

    goal_is_physics = any(term in goal_text for term in physics_terms)
    doc_is_math = any(term in domain for term in math_terms) or "conversion graph" in doc_text
    if goal_is_physics and doc_is_math and not any(term in doc_text for term in physics_terms):
        return False

    goal_is_math = any(term in goal_text for term in math_terms)
    doc_is_physics = any(term in domain for term in physics_terms)
    if goal_is_math and doc_is_physics and not any(term in doc_text for term in math_terms):
        return False

    return True


class DocumentIndexService:
    """
    Intelligent Related-Context & Study Material Problem Indexing Service.
    Analyzes uploaded study materials (exercise sheets, case studies, textbooks, lecture notes, visual assets)
    across all academic domains to extract:
    - Material kind (exercise_sheet, reference_text, study_notes, unrelated_asset, unreadable_asset).
    - Academic domain / subject (derived dynamically by LLM without hardcoded restrictions).
    - Inventory of discrete actionable tasks/problems (identifiers, titles, page locations, problem statements).
    - Recommended pedagogical strategy (select_task, resolve_task, explore_material, unrelated_asset, unreadable_asset).

    Cached per unique document fingerprint to guarantee sub-millisecond retrieval on recurring sessions.
    """

    def get_document_fingerprint(self, doc: ProjectDocument) -> str:
        from app.core.config import get_settings
        model = get_settings().QWEN_VISION_MODEL
        ident = f"qwen-visual-v2:{model}:{doc.id}:{doc.filename}:{doc.size_bytes}:{doc.file_path}"
        return hashlib.sha256(ident.encode("utf-8")).hexdigest()

    async def index_document(self, doc: ProjectDocument) -> Dict[str, Any]:
        """
        Extracts and indexes the structural problem inventory in a single ProjectDocument.
        Returns a rich, backwards-compatible dictionary with material kind, domain, summary, tasks, and strategy.
        """
        fp = self.get_document_fingerprint(doc)
        cached = await cache_service.get_problem_index(fp)
        if cached:
            try:
                data = json.loads(cached)
                logger.info(f"[DocumentIndex] Cache HIT for '{doc.filename}' ({len(data.get('problems', data.get('tasks', [])))} tasks).")
                return data
            except Exception as e:
                logger.warning(f"[DocumentIndex] Failed to parse cached index for '{doc.filename}': {e}")

        from app.shared.tools.document_tool import extract_text_for_indexing
        try:
            raw_text, total_pages = await extract_text_for_indexing(doc, max_pages=8, max_chars=14000)
        except Exception as ext_err:
            logger.error(f"[DocumentIndex] Failed to extract text for '{doc.filename}': {ext_err}")
            raw_text, total_pages = "", 0

        clean_text = (raw_text or "").strip()
        if not clean_text or len(clean_text) < 15:
            unreadable_result = {
                "document_id": str(doc.id),
                "filename": doc.filename,
                "kind": DocumentKind.UNREADABLE.value,
                "material_kind": StudyMaterialKind.UNREADABLE_ASSET.value,
                "subject": "Unknown",
                "domain": "Unknown",
                "summary": "Document content could not be legibly extracted.",
                "context_summary": "Document content could not be legibly extracted.",
                "problems": [],
                "tasks": [],
                "total_problems": 0,
                "total_tasks": 0,
                "opening_mode": TutorOpeningMode.UNREADABLE_MATERIAL.value,
                "strategy": TutorInteractionStrategy.UNREADABLE_ASSET.value,
            }
            return unreadable_result

        # Prompt LLM to analyze the document structure and task inventory across any discipline
        system_instruction = (
            "You are a super-intelligent educational content analyzer and cognitive profiler for an advanced AI personal tutoring platform. "
            "Analyze the extracted text from the student's uploaded document and construct the structural and task inventory of the visually inspected pages only.\n\n"
            "Respond ONLY with a valid JSON object matching this schema:\n"
            "{\n"
            '  "kind": "worksheet" | "textbook" | "notes" | "not_homework" | "unreadable",\n'
            '  "material_kind": "exercise_sheet" | "reference_text" | "study_notes" | "unrelated_asset" | "unreadable_asset",\n'
            '  "subject": "Academic discipline or professional subject (e.g. Mathematics, Mechanical Engineering, Constitutional Law, Pathology, Macroeconomics, Literature, Computer Science, or Non-Academic)",\n'
            '  "summary": "1-2 concise, objective sentences summarizing the exact substantive content or visual depiction",\n'
            '  "is_homework": boolean,\n'
            '  "has_actionable_tasks": boolean,\n'
            '  "problems": [\n'
            '    {\n'
            '      "number": "Task or problem identifier, e.g. 1, 2a, Q3, Case 4, Exercise 5",\n'
            '      "label": "Short descriptive label or objective",\n'
            '      "page": 1,\n'
            '      "text": "Verbatim problem statement or task description from the document"\n'
            '    }\n'
            '  ]\n'
            "}\n\n"
            "RULES:\n"
            "1. UNRELATED ASSET DISCRIMINATION: If the image is a photograph of animals, nature, memes, personal objects, food, receipts, selfies, landscapes, gaming, or anything non-academic with NO study problems or exercises, you MUST classify kind as 'not_homework', material_kind as 'unrelated_asset', set is_homework and has_actionable_tasks to false, leave problems empty, and describe exactly what it depicts in 'summary'.\n"
            "2. EXERCISE SHEET / WORKSHEET: If this contains practice problems, quizzes, tests, homework sheets, or case exercises across ANY discipline, classify kind as 'worksheet', material_kind as 'exercise_sheet', set is_homework to true, and list EVERY numbered problem clearly.\n"
            "3. REFERENCE TEXT: If it is a textbook, book chapter, or slide deck with reading material and optional exercises, classify kind as 'textbook', material_kind as 'reference_text'.\n"
            "4. STUDY NOTES: If it is purely explanatory notes, essay text, or conceptual slides without discrete exercises, classify kind as 'notes', material_kind as 'study_notes', and leave problems as an empty array.\n"
            "5. TRUTHFULNESS: NEVER invent or hallucinate problems that do not appear in the text.\n"
            "6. Do NOT include markdown code fences (like ```json), output raw JSON only."
        )

        user_prompt = (
            f"Document Filename: {doc.filename}\n"
            f"Qwen visual observations (partial document scan):\n{clean_text[:12000]}"
        )

        parsed: Dict[str, Any] = {}
        try:
            from app.core.llm import llm_service
            raw_parsed = await asyncio.wait_for(
                llm_service.generate_json_from_prompt(
                    prompt=user_prompt,
                    system_instruction=system_instruction,
                    temperature=0.1,
                    max_tokens=2048
                ),
                timeout=12.0
            )
            if isinstance(raw_parsed, dict):
                parsed = raw_parsed
        except Exception as llm_err:
            logger.warning(f"[DocumentIndex] LLM indexing timed out or failed for '{doc.filename}': {llm_err}")

        # Normalize kind & material_kind
        raw_kind = str(parsed.get("material_kind") or parsed.get("kind", "")).lower()
        is_hw = parsed.get("is_homework", parsed.get("has_actionable_tasks", True))

        if "not_homework" in raw_kind or "unrelated" in raw_kind or "irrelevant" in raw_kind or is_hw is False:
            kind_enum = DocumentKind.NOT_HOMEWORK
            mat_enum = StudyMaterialKind.UNRELATED_ASSET
        elif "worksheet" in raw_kind or "exercise" in raw_kind or "homework" in raw_kind:
            kind_enum = DocumentKind.WORKSHEET
            mat_enum = StudyMaterialKind.EXERCISE_SHEET
        elif "textbook" in raw_kind or "reference" in raw_kind or "book" in raw_kind or "chapter" in raw_kind:
            kind_enum = DocumentKind.TEXTBOOK
            mat_enum = StudyMaterialKind.REFERENCE_TEXT
        elif "notes" in raw_kind or "lecture" in raw_kind or "reading" in raw_kind:
            kind_enum = DocumentKind.NOTES
            mat_enum = StudyMaterialKind.STUDY_NOTES
        elif "unreadable" in raw_kind:
            kind_enum = DocumentKind.UNREADABLE
            mat_enum = StudyMaterialKind.UNREADABLE_ASSET
        else:
            has_problems = bool(parsed.get("problems") or parsed.get("tasks"))
            kind_enum = DocumentKind.WORKSHEET if has_problems else DocumentKind.NOTES
            mat_enum = StudyMaterialKind.EXERCISE_SHEET if has_problems else StudyMaterialKind.STUDY_NOTES

        problems_list: List[Dict[str, Any]] = []
        raw_problems = parsed.get("problems") or parsed.get("tasks") or []
        if isinstance(raw_problems, list):
            for p in raw_problems:
                if isinstance(p, dict):
                    num_val = str(p.get("number") or p.get("identifier") or len(problems_list) + 1)
                    lbl_val = str(p.get("label") or p.get("title") or "").strip()
                    txt_val = str(p.get("text") or p.get("content") or "").strip()
                    problems_list.append({
                        "number": num_val,
                        "identifier": num_val,
                        "label": lbl_val,
                        "title": lbl_val,
                        "page": int(p.get("page", 1) or 1),
                        "text": txt_val,
                        "content": txt_val,
                    })

        total_problems = len(problems_list)
        if kind_enum == DocumentKind.NOT_HOMEWORK:
            opening_mode = TutorOpeningMode.NOT_HOMEWORK
            strategy_mode = TutorInteractionStrategy.UNRELATED_ASSET
        elif kind_enum == DocumentKind.UNREADABLE:
            opening_mode = TutorOpeningMode.UNREADABLE_MATERIAL
            strategy_mode = TutorInteractionStrategy.UNREADABLE_ASSET
        elif total_problems >= 2:
            opening_mode = TutorOpeningMode.PICK_PROBLEM
            strategy_mode = TutorInteractionStrategy.SELECT_TASK
        elif total_problems == 1:
            opening_mode = TutorOpeningMode.SOLVE_SINGLE
            strategy_mode = TutorInteractionStrategy.RESOLVE_TASK
        elif kind_enum == DocumentKind.TEXTBOOK:
            opening_mode = TutorOpeningMode.EXPLORE_MATERIAL
            strategy_mode = TutorInteractionStrategy.EXPLORE_MATERIAL
        else:
            opening_mode = TutorOpeningMode.EXPLORE_MATERIAL
            strategy_mode = TutorInteractionStrategy.EXPLORE_MATERIAL

        subject_val = str(parsed.get("subject") or parsed.get("domain") or "General").strip()
        summary_val = str(parsed.get("summary") or parsed.get("context_summary") or "").strip()

        result = {
            "document_id": str(doc.id),
            "filename": doc.filename,
            "kind": kind_enum.value,
            "material_kind": mat_enum.value,
            "subject": subject_val,
            "domain": subject_val,
            "summary": summary_val,
            "context_summary": summary_val,
            "problems": problems_list,
            "tasks": problems_list,
            "total_problems": total_problems,
            "total_tasks": total_problems,
            "opening_mode": opening_mode.value,
            "strategy": strategy_mode.value,
        }

        # Cache for 7 days
        try:
            await cache_service.set_problem_index(fp, json.dumps(result))
            logger.info(f"[DocumentIndex] Successfully indexed '{doc.filename}': kind={kind_enum.value}, problems={total_problems}, mode={opening_mode.value}")
        except Exception as c_err:
            logger.warning(f"[DocumentIndex] Failed to cache index: {c_err}")

        return result

    async def get_session_documents_index(
        self,
        documents: List[ProjectDocument],
        active_doc_id: Optional[uuid.UUID | str] = None,
        *,
        cached_only: bool = False,
        session_goal: Optional[str] = None,
        session_name: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Indexes all attached documents for a session and builds the structured prompt context.
        Provides both <related_context_analysis> and <document_homework_index> for seamless compatibility.
        """
        if not documents:
            return {
                "indexes": [],
                "primary_index": None,
                "overall_opening_mode": TutorOpeningMode.OPEN_QUESTION.value,
                "prompt_context": ""
            }

        async def load_index(doc: ProjectDocument):
            if not cached_only:
                return await self.index_document(doc)
            cached = await cache_service.get_problem_index(self.get_document_fingerprint(doc))
            return json.loads(cached) if cached else None

        tasks = [load_index(doc) for doc in documents]
        indexes = await asyncio.gather(*tasks, return_exceptions=True)

        valid_indexes: List[Dict[str, Any]] = []
        for i, idx in enumerate(indexes):
            if isinstance(idx, dict):
                valid_indexes.append(idx)
            elif idx is not None:
                logger.error(f"[DocumentIndex] Error indexing doc {documents[i].filename}: {idx}")

        if not valid_indexes:
            return {
                "indexes": [],
                "primary_index": None,
                "overall_opening_mode": TutorOpeningMode.OPEN_QUESTION.value,
                "prompt_context": ""
            }

        primary = None
        if active_doc_id:
            s_active = str(active_doc_id)
            for idx in valid_indexes:
                if idx.get("document_id") == s_active:
                    primary = idx
                    break

        if not primary:
            # Check if any document is relevant to the session's topic/goal
            relevant_indexes = [
                idx for idx in valid_indexes
                if _is_doc_relevant_to_session(idx, session_goal, session_name)
            ]
            # Among relevant documents, prefer worksheets with tasks
            for idx in relevant_indexes:
                if (idx.get("kind") == DocumentKind.WORKSHEET.value or idx.get("material_kind") == StudyMaterialKind.EXERCISE_SHEET.value) and idx.get("total_problems", 0) > 0:
                    primary = idx
                    break
            if not primary and relevant_indexes:
                primary = relevant_indexes[0]

        is_primary_relevant = True
        if not primary:
            # All project documents are unrelated to current session topic
            primary = valid_indexes[0]
            is_primary_relevant = False
            overall_opening_mode = TutorOpeningMode.OPEN_QUESTION.value
        else:
            is_primary_relevant = _is_doc_relevant_to_session(primary, session_goal, session_name)
            if not is_primary_relevant:
                overall_opening_mode = TutorOpeningMode.OPEN_QUESTION.value
            else:
                overall_opening_mode = primary.get("opening_mode", TutorOpeningMode.OPEN_QUESTION.value)

        # Build clean markdown prompt context
        lines = [
            "<related_context_analysis>",
            "<!-- Reference identifier: <document_homework_index> -->",
            "STUDENT UPLOADED STUDY MATERIALS & RELATED CONTEXT INVENTORY:"
        ]

        for idx in valid_indexes:
            fname = idx.get("filename", "document")
            kind = idx.get("kind", "notes")
            mat_kind = idx.get("material_kind", kind)
            domain = idx.get("domain", idx.get("subject", "General"))
            total_p = idx.get("total_problems", 0)
            summary = idx.get("summary", "")
            d_id = idx.get("document_id", "")
            problems = idx.get("problems", [])

            lines.append(f"\nDOCUMENT: '{fname}' (ID: {d_id} | Domain: {domain} | Type: {mat_kind.upper()} | {total_p} tasks identified)")
            if summary:
                lines.append(f"• Summary: {summary}")

            if kind == DocumentKind.UNREADABLE.value or mat_kind == StudyMaterialKind.UNREADABLE_ASSET.value:
                lines.append("• STATUS: Illegible or extraction empty. Tell the student honestly you cannot read it clearly.")
            elif problems:
                lines.append(f"• Actionable Tasks Identified on '{fname}':")
                for p in problems[:10]:
                    num = p.get("number", "")
                    lbl = p.get("label", "")
                    pg = p.get("page", 1)
                    txt = p.get("text", "")
                    preview = f" - '{txt[:100]}'" if txt else ""
                    lines.append(f"  - Problem {num} (Page {pg}): {lbl}{preview}")
            else:
                lines.append("• Expository/Reference material without numbered problem sets.")

        lines.append("\nPERSONAL TUTOR OPENING & PROBLEM-SOLVING MANDATE:")
        if overall_opening_mode in (TutorOpeningMode.PICK_PROBLEM.value, TutorInteractionStrategy.SELECT_TASK.value) and is_primary_relevant:
            probs = primary.get("problems", [])
            p_nums = [str(p.get("number")) for p in probs[:5]]
            p_str = ", ".join(f"Problem {n}" for n in p_nums)
            primary_fname = primary.get("filename", "worksheet")
            primary_id = primary.get("document_id", "")
            lines.append(
                f"1. OPENING TURN (MULTIPLE PROBLEMS / TASKS DETECTED): You have study material '{primary_fname}' with multiple problems ({p_str}).\n"
                f"   - On the blackboard: IMMEDIATELY display the material/image using `manage_board_grid(action='add', content_type='image', content='/api/v1/documents/{primary_id}/pages/1')`.\n"
                f"   - Spoken TTS: Greet warmly and ask which problem the student wants to tackle first (e.g. 'I see the exercises on your worksheet! Which problem would you like to start with, or shall we begin with Problem 1?').\n"
                f"   - NEVER ask 'What do you see in the image?' — you already know what is on the page!\n"
                f"   - BOARD ACCURACY: If the blackboard is currently empty, do NOT claim 'I see you have X on the board'. If you post the worksheet card in this turn, you may say 'I\\'ve placed your worksheet on the board'."
            )
        elif overall_opening_mode in (TutorOpeningMode.SOLVE_SINGLE.value, TutorInteractionStrategy.RESOLVE_TASK.value) and is_primary_relevant:
            primary_fname = primary.get("filename", "worksheet")
            prob = primary.get("problems", [{}])[0]
            lines.append(
                f"1. OPENING TURN (SINGLE PROBLEM): Exactly 1 problem detected ({prob.get('label') or prob.get('number')}).\n"
                f"   - On the blackboard: Post the problem image or text card immediately.\n"
                f"   - Spoken TTS: State that you're ready to solve it together, and start walking through the first step!\n"
            )
        elif overall_opening_mode in (TutorOpeningMode.NOT_HOMEWORK.value, TutorInteractionStrategy.UNRELATED_ASSET.value):
            primary_fname = primary.get("filename", "image")
            img_desc = primary.get("summary") or "a non-academic image or photo"
            lines.append(
                f"1. OPENING TURN (NON-HOMEWORK / UNRELATED IMAGE DETECTED):\n"
                f"   - File '{primary_fname}' does NOT contain homework, math problems, questions, or academic exercises.\n"
                f"   - What this file actually depicts: '{img_desc}'.\n"
                f"   - BOARD RULE: DO NOT display this image on the board as homework! Keep the blackboard clean.\n"
                f"   - Spoken TTS: Tell the student warmly, directly, and honestly what you see:\n"
                f"     'I looked at the image you uploaded, and it looks like {img_desc} rather than a homework worksheet. I can\\'t find any questions or exercises to solve! Could you please provide your actual homework document or tell me what problem to work on?'\n"
                f"   - NEVER pretend you see homework, numbers, or exercises where none exist!"
            )
        elif overall_opening_mode in (TutorOpeningMode.UNREADABLE_MATERIAL.value, TutorInteractionStrategy.UNREADABLE_ASSET.value):
            lines.append(
                "1. OPENING TURN (UNREADABLE MATERIAL): The document text could not be clearly resolved.\n"
                "   - Spoken TTS: Tell the student honestly that you're having trouble clearly reading the uploaded file, and ask if they can clarify what problem they want to work on or type it out.\n"
                "   - Do NOT invent imaginary exercises!"
            )
        else:
            primary_fname = primary.get("filename", "document")
            effective_topic = session_goal or session_name or "today's topic"
            if is_primary_relevant and active_doc_id:
                lines.append(
                    f"1. OPENING TURN (STUDY MATERIAL): Document '{primary_fname}' is active.\n"
                    f"   - On the blackboard: Display the relevant substantive page or concept card.\n"
                    f"   - Spoken TTS: Welcome the student warmly, introduce the topic '{effective_topic}', and ask which chapter or topic they want to master today."
                )
            else:
                lines.append(
                    f"1. OPENING TURN (TOPIC-FIRST SESSION): The current session learning goal is '{effective_topic}'.\n"
                    f"   - Note: Attached project documents are reference materials only. Do NOT force or display an unrelated document unless the learner explicitly asks for it.\n"
                    f"   - Spoken TTS: Welcome the student warmly to their {effective_topic} lesson and introduce the core concept in one sentence."
                )

        lines.append(
            "\n2. STEP-BY-STEP SOLVING DISCIPLINE (TRUE PERSONAL TUTOR):\n"
            "- When a problem is selected or when the student asks how to solve something:\n"
            "  * YOU MUST SOLVE IT ON THE BOARD STEP BY STEP! Show every single calculation, equation, and principle clearly in LaTeX/text cards on the blackboard.\n"
            "  * Spoken audio: Explain the intuition and reasoning behind the step warmly and clearly (15-25 words per turn).\n"
            "  * NEVER test or interrogate a student who came for help! If they ask how to solve it, they DO NOT know how to solve it — explain and demonstrate it!\n"
            "  * AFTER solving the problem completely on the board, celebrate their progress, and ask:\n"
            "    'Would you like to try the next problem yourself, or would you like me to walk through that one with you too?'\n"
            "  * If they want you to walk through the next one, solve it step-by-step just like the first!"
        )

        lines.append("</related_context_analysis>")
        lines.append("<!-- End of <document_homework_index> -->")

        return {
            "indexes": valid_indexes,
            "primary_index": primary,
            "overall_opening_mode": overall_opening_mode,
            "prompt_context": "\n".join(lines)
        }


document_index_service = DocumentIndexService()

