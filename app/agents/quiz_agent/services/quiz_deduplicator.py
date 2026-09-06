import re
from typing import List
from app.agents.quiz_agent.schemas import LLMQuizQuestion


class QuizDeduplicator:
    @staticmethod
    def normalize_question_stem(text: str) -> str:
        """
        Normalizes a question stem for duplicate detection:
        - strips LaTeX math indicators ($)
        - lowercases
        - removes non-alphanumeric chars
        - removes excess whitespace
        """
        if not text:
            return ""
        cleaned = re.sub(r'\$\$?', '', text)
        cleaned = re.sub(r'[^a-zA-Z0-9\s]', '', cleaned.lower())
        return ' '.join(cleaned.split())

    @classmethod
    def is_duplicate_question(
        cls,
        candidate: LLMQuizQuestion,
        existing_questions: List[LLMQuizQuestion],
    ) -> bool:
        """
        Determines whether a candidate question duplicates an already accepted question.
        Uses exact normalized match, high Jaccard token overlap, substring containment,
        and option similarity.
        """
        cand_text = (candidate.question_text or candidate.question or "").strip()
        cand_norm = cls.normalize_question_stem(cand_text)
        if not cand_norm or len(cand_norm) < 5:
            return True  # Malformed or trivial stem

        cand_words = set(w for w in cand_norm.split() if len(w) > 2)

        # Extract normalized candidate options
        cand_opts = set()
        for opt in candidate.options:
            opt_text = getattr(opt, "text", "") if hasattr(opt, "text") else (opt.get("text", "") if isinstance(opt, dict) else str(opt))
            norm_opt = cls.normalize_question_stem(opt_text)
            if norm_opt:
                cand_opts.add(norm_opt)

        for existing in existing_questions:
            ex_text = (existing.question_text or existing.question or "").strip()
            ex_norm = cls.normalize_question_stem(ex_text)

            # 1. Exact or near-exact match on normalized stem
            if cand_norm == ex_norm:
                return True

            # 2. Substring containment if length is high (>85% overlap)
            if len(cand_norm) > 20 and len(ex_norm) > 20:
                if cand_norm in ex_norm or ex_norm in cand_norm:
                    ratio = min(len(cand_norm), len(ex_norm)) / max(len(cand_norm), len(ex_norm))
                    if ratio > 0.85:
                        return True

            # 3. High Jaccard token similarity (> 85% word overlap on question stem)
            if cand_words:
                ex_words = set(w for w in ex_norm.split() if len(w) > 2)
                if ex_words:
                    intersection = len(cand_words & ex_words)
                    union = len(cand_words | ex_words)
                    if union > 0 and (intersection / union) >= 0.85:
                        return True

            # 4. Options identity: if 3 or 4 options are identical, it's testing the exact same MCQ
            if len(cand_opts) >= 3:
                ex_opts = set()
                for opt in existing.options:
                    opt_text = getattr(opt, "text", "") if hasattr(opt, "text") else (opt.get("text", "") if isinstance(opt, dict) else str(opt))
                    norm_opt = cls.normalize_question_stem(opt_text)
                    if norm_opt:
                        ex_opts.add(norm_opt)
                if len(cand_opts & ex_opts) >= 3:
                    return True

        return False
