from typing import List, Optional, Any
from pydantic import BaseModel, Field, model_validator


class LLMQuizOption(BaseModel):
    id: str = Field(..., description="Option identifier: 'A', 'B', 'C', or 'D'")
    text: str = Field(..., description="The option answer text (formatted with LaTeX math '$...$' if mathematical)")


class LLMQuizQuestion(BaseModel):
    question_text: Optional[str] = Field(None, description="The clear question stem (formatted with LaTeX math '$...$' if mathematical)")
    question: Optional[str] = Field(None, description="Alternative field name for question_text")
    options: List[LLMQuizOption] = Field(..., description="Exactly 4 distinct options ('A', 'B', 'C', 'D')")
    correct_option_id: str = Field(..., description="The unambiguously correct option ('A', 'B', 'C', or 'D')")
    explanation: str = Field(default="", description="In-depth pedagogical explanation of the solution, resolving misconceptions with LaTeX math")
    difficulty: Optional[str] = Field(None, description="Question difficulty: 'easy', 'medium', 'hard', or 'hardcore'")
    topic: Optional[str] = Field(None, description="The specific subtopic or curriculum concept tested")
    estimated_seconds: int = Field(
        60,
        description="Realistic time in seconds (20-300) required for a student to solve this question based on difficulty, length, and calculations"
    )

    @model_validator(mode="before")
    @classmethod
    def normalize_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            # Normalize options if passed as dict {'A': '...', 'B': '...'}
            opts = data.get("options")
            if isinstance(opts, dict):
                data["options"] = [{"id": str(k).strip().upper(), "text": str(v).strip()} for k, v in opts.items()]
            elif isinstance(opts, list):
                norm_opts = []
                for o in opts:
                    if isinstance(o, dict):
                        oid = str(o.get("id") or o.get("key") or o.get("label") or "A").strip().upper()
                        otext = str(o.get("text") or o.get("value") or o.get("content") or "").strip()
                        norm_opts.append({"id": oid, "text": otext})
                    elif isinstance(o, str):
                        norm_opts.append({"id": chr(65 + len(norm_opts)), "text": o.strip()})
                    elif hasattr(o, "id") and hasattr(o, "text"):
                        norm_opts.append({"id": str(o.id).strip().upper(), "text": str(o.text).strip()})
                data["options"] = norm_opts

            # Normalize correct_option_id
            if not data.get("correct_option_id"):
                for alt_key in ["correct_answer", "answer", "correct", "correctOptionId", "correct_option"]:
                    if data.get(alt_key):
                        data["correct_option_id"] = str(data[alt_key]).strip().upper()
                        break
            if not data.get("correct_option_id"):
                data["correct_option_id"] = "A"

            if not data.get("explanation"):
                data["explanation"] = "Correct answer determined by curriculum standards."
        return data

    @model_validator(mode="after")
    def populate_question_text(self) -> "LLMQuizQuestion":
        if not self.question_text and self.question:
            self.question_text = self.question
        elif not self.question and self.question_text:
            self.question = self.question_text
        if not self.question_text:
            self.question_text = "Question"
        return self


class LLMQuizResponse(BaseModel):
    questions: List[LLMQuizQuestion] = Field(..., description="List of generated MCQ questions")


LLMQuizBatch = LLMQuizResponse

__all__ = [
    "LLMQuizOption",
    "LLMQuizQuestion",
    "LLMQuizResponse",
    "LLMQuizBatch",
]
