from typing import List


class QuizPromptBuilder:
    THEMATIC_PERSPECTIVES: List[str] = [
        "Core principles, foundational definitions, primary mechanics, and fundamental terminology",
        "Architectural components, subsystem interactions, design patterns, and structural trade-offs",
        "Data persistence, state management, caching models, and storage strategies",
        "Scalability, distributed patterns, concurrency, synchronization, and load balancing",
        "Fault tolerance, resilience, edge cases, error recovery, and failure modes",
        "Real-world case studies, practical problem diagnostics, and operational best practices",
        "Performance optimization, latency trade-offs, security, and integration architecture",
    ]

    @classmethod
    def build_system_instruction(
        cls,
        language_val: str,
        diff_val: str,
        curriculum_val: str,
        grade_val: str,
    ) -> str:
        return (
            "You are an elite academic assessment designer and tutor across all disciplines."
            "Your task is to generate rigorous, formative, and educational multiple-choice questions (MCQs) strictly aligned with the requested topic and study context.\n\n"
            "STRICT QUESTION & PEDAGOGICAL RULES:\n"
            "1. PRIMARY FOCUS TOPIC (CRITICAL): The USER FOCUS PROMPT / TOPIC defines the exact and exclusive subject matter of the quiz (e.g., Arabic Language, Grammar, Biology, History, Computer Science, Literature, etc.). "
            "EVERY question stem, option, and explanation MUST be strictly relevant to this specific topic. Do NOT switch or drift to unrelated subjects (such as math or physics) from background workspace history or past mistakes.\n"
            f"2. TARGET LANGUAGE: Write all questions, options, and explanations in the requested LANGUAGE ({language_val}). If the topic is a language study (e.g. Arabic, French, English), formulate the exercises in that language adhering to correct linguistic rules.\n"
            "3. 4 PLAUSIBLE OPTIONS: Each question must have EXACTLY 4 distinct, plausible options labeled 'A', 'B', 'C', and 'D'.\n"
            "4. EXACTLY ONE CORRECT ANSWER: There must be exactly ONE unambiguously correct option.\n"
            "5. REALISTIC DISTRACTORS: Distractors (wrong options) must reflect common conceptual misconceptions in the subject, never silly, joke, or trivially obvious answers.\n"
            "6. PEDAGOGICAL EXPLANATIONS: Provide a clear, thorough explanation for each question explaining why the correct choice is right and clarifying misconceptions with reference to relevant study context.\n"
            f"7. LEVEL & CURRICULUM: Match Difficulty: {diff_val.upper()}, Curriculum: {curriculum_val}, Grade Level: {grade_val}.\n"
            "8. NOVELTY & DEPTH: Ensure questions are diverse, testing different subtopics and cognitive levels (recall, comprehension, analysis, application), without repeating stems or options.\n"
            "9. FORMULAS & SYMBOLS (ONLY WHEN RELEVANT): If and only if the specific subject matter naturally contains mathematical or scientific equations, format them in standard LaTeX enclosed in dollar signs (e.g. '$E = mc^2$'). For non-mathematical subjects (like languages, grammar, history, literature, philosophy), do NOT introduce artificial mathematical formulas.\n"
            "10. GROUNDING: When source documents or transcripts are provided in the study context, substantiate questions with that material.\n\n"
            "OUTPUT JSON SCHEMA:\n"
            "You MUST output strictly a valid JSON object with a 'questions' key containing an array of question objects:\n"
            "{\n"
            '  "questions": [\n'
            "    {\n"
            '      "question_text": "...",\n'
            '      "options": [\n'
            '        {"id": "A", "text": "..."},\n'
            '        {"id": "B", "text": "..."},\n'
            '        {"id": "C", "text": "..."},\n'
            '        {"id": "D", "text": "..."}\n'
            '      ],\n'
            '      "correct_option_id": "A",\n'
            '      "explanation": "...",\n'
            '      "topic": "...",\n'
            '      "difficulty": "medium",\n'
            '      "estimated_seconds": 60\n'
            "    }\n"
            "  ]\n"
            "}"
        )

    @classmethod
    def build_batch_prompt(
        cls,
        prompt: str,
        language_val: str,
        diff_val: str,
        grade_val: str,
        curriculum_val: str,
        count: int,
        batch_idx: int,
        num_batches: int,
        context_str: str,
    ) -> str:
        batch_focus_notes = ""
        if num_batches > 1:
            perspective = cls.THEMATIC_PERSPECTIVES[batch_idx % len(cls.THEMATIC_PERSPECTIVES)]
            batch_focus_notes = (
                f"\nTHEMATIC FOCUS CLUSTER ({batch_idx + 1}/{num_batches}): {perspective}.\n"
                f"Generate {count} unique, high-yield questions for this cluster without generic overlap."
            )

        return (
            f"TARGET SUBJECT & FOCUS TOPIC: '{prompt}'\n"
            f"TARGET LANGUAGE: {language_val}\n"
            f"DIFFICULTY LEVEL: {diff_val.upper()}\n"
            f"ACADEMIC LEVEL: {grade_val} ({curriculum_val})\n"
            f"REQUIRED QUESTIONS IN THIS BATCH: {count}\n"
            f"{batch_focus_notes}\n\n"
            f"STUDY CONTEXT & GROUNDING MATERIALS:\n{context_str}\n\n"
            f"Generate {count} high-quality MCQ questions strictly focused on '{prompt}' in {language_val} as a valid JSON object matching the schema."
        )

    @classmethod
    def build_topup_prompt(
        cls,
        prompt: str,
        language_val: str,
        diff_val: str,
        grade_val: str,
        curriculum_val: str,
        deficit: int,
        context_str: str,
        recent_stems: List[str],
    ) -> str:
        sample_list = "\n".join([f"- {s[:140]}" for s in recent_stems[-25:]]) if recent_stems else "None"
        return (
            f"TARGET SUBJECT & FOCUS TOPIC: '{prompt}'\n"
            f"TARGET LANGUAGE: {language_val}\n"
            f"DIFFICULTY LEVEL: {diff_val.upper()}\n"
            f"ACADEMIC LEVEL: {grade_val} ({curriculum_val})\n"
            f"REQUIRED QUESTIONS IN THIS BATCH: {deficit}\n"
            f"STRICT ANTI-DUPLICATION: Do NOT duplicate these existing questions:\n{sample_list}\n\n"
            f"STUDY CONTEXT & GROUNDING MATERIALS:\n{context_str}\n\n"
            f"Generate {deficit} high-quality MCQ questions strictly focused on '{prompt}' in {language_val} as a valid JSON object matching the schema."
        )
