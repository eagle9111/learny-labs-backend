from enum import Enum

class Provider(str, Enum):
    GOOGLE = "google"
    JWT = "jwt"


class DiagramContentType(str, Enum):
    """Content types that represent visual/diagram board items."""
    JSON_TABLE = "json_table"
    JSON_CHART = "json_chart"
    MERMAID_DIAGRAM = "mermaid_diagram"
    GRAPH = "graph"
    DIAGRAM = "diagram"
    DRAWING = "drawing"


class LearningStyle(str, Enum):
    VISUAL = "visual"
    AUDITORY = "auditory"
    KINESTHETIC = "kinesthetic"
    READING_WRITING = "reading_writing"
    UNKNOWN = "unknown"

class PreferredPace(str, Enum):
    SLOW = "slow"
    MODERATE = "moderate"
    FAST = "fast"
    ADAPTIVE = "adaptive"


class LessonPlanStatus(str, Enum):
    ACTIVE = "active"
    COMPLETED = "completed"

class FrustrationTolerance(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"

class AttentionSpan(str, Enum):
    SHORT = "short"
    AVERAGE = "average"
    LONG = "long"

class MotivationLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"

class FeedbackStyle(str, Enum):
    DIRECT = "direct"
    GENTLE = "gentle"
    SOCRATIC = "socratic"

class CommunicationStyle(str, Enum):
    BRIEF = "brief"
    DETAILED = "detailed"
    EXPRESSIVE = "expressive"


class TeachingApproach(str, Enum):
    VISUAL_FIRST = "VISUAL_FIRST"
    ANALOGY_DRIVEN = "ANALOGY_DRIVEN"
    SOCRATIC = "SOCRATIC"
    STEP_BY_STEP = "STEP_BY_STEP"
    EXAMPLE_HEAVY = "EXAMPLE_HEAVY"


class QuizDifficulty(str, Enum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"
    HARDCORE = "hardcore"


class QuizStatus(str, Enum):
    PENDING = "pending"
    GENERATING = "generating"
    READY = "ready"
    FAILED = "failed"

