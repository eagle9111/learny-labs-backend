from enum import Enum

class Provider(str, Enum):
    GOOGLE = "google"
    JWT = "jwt"


class OrgUserRole(str, Enum):
    SUPER_ADMIN = "super_admin"
    ORG_OWNER = "org_owner"
    STUDENT = "student"


class OrgUserStatus(str, Enum):
    ACTIVE = "active"
    DISABLED = "disabled"


class AdminUserStatusFilter(str, Enum):
    ALL = "all"
    ACTIVE = "active"
    BLOCKED = "blocked"


class AdminUserAccountTypeFilter(str, Enum):
    ALL = "all"
    PERSONAL = "personal"
    ORG_OWNER = "org_owner"
    ORG_MEMBER = "org_member"
    SUPER_ADMIN = "super_admin"


class AdminOrgStatusFilter(str, Enum):
    ALL = "all"
    ACTIVE = "active"
    NOT_ACTIVATED = "not_activated"


class AdminSessionStatusFilter(str, Enum):
    ALL = "all"
    ACTIVE = "active"
    BLOCKED = "blocked"


class DiagramContentType(str, Enum):
    """Content types that represent visual/diagram board items."""
    JSON_TABLE = "json_table"
    JSON_CHART = "json_chart"
    MERMAID_DIAGRAM = "mermaid_diagram"
    GRAPH = "graph"
    DIAGRAM = "diagram"
    DRAWING = "drawing"


class MediaItemStatus(str, Enum):
    """Execution and verification status for blackboard items, simulations, and media."""
    SUCCESS = "success"
    WORKING = "working"
    FAILED = "failed"
    ERROR = "error"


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


class NotificationType(str, Enum):
    LIMIT_INCREASE_REQUEST = "limit_increase_request"
    SUPPORT_INQUIRY = "support_inquiry"
    GENERAL = "general"


class NotificationStatus(str, Enum):
    PENDING = "pending"
    REPLIED = "replied"
    RESOLVED = "resolved"
    REJECTED = "rejected"


class AdminNotificationStatusFilter(str, Enum):
    ALL = "all"
    PENDING = "pending"
    REPLIED = "replied"
    RESOLVED = "resolved"
    REJECTED = "rejected"


class AdminNotificationTypeFilter(str, Enum):
    ALL = "all"
    LIMIT_INCREASE_REQUEST = "limit_increase_request"
    SUPPORT_INQUIRY = "support_inquiry"
    GENERAL = "general"


class HelpReportCategory(str, Enum):
    BUG_REPORT = "bug_report"
    ACCOUNT_ISSUE = "account_issue"
    FEATURE_REQUEST = "feature_request"
    GENERAL_INQUIRY = "general_inquiry"
    ABUSE_REPORT = "abuse_report"
    FAIR_USAGE_UNFREEZE = "fair_usage_unfreeze"


class SessionFlagReason(str, Enum):
    """Reasons a session may be flagged by the automated fair usage system."""
    BURST_VELOCITY = "burst_velocity"
    TIMER_EVASION = "timer_evasion"
    EXTREME_TOKEN_LIFETIME = "extreme_token_lifetime"


class PricingPlanCategory(str, Enum):
    USERS = "users"
    ORG = "org"


class AdminReviewRatingFilter(str, Enum):
    ALL = "all"
    FIVE_STARS = "5"
    FOUR_STARS = "4"
    THREE_STARS = "3"
    TWO_STARS = "2"
    ONE_STAR = "1"


class AdminReviewSortBy(str, Enum):
    NEWEST = "newest"
    OLDEST = "oldest"
    RATING_HIGH = "rating_high"
    RATING_LOW = "rating_low"


class PaymentCurrency(str, Enum):
    USD = "USD"



class PaymentStatus(str, Enum):
    PENDING = "pending"
    SUCCESS = "success"
    FAILED = "failed"
    REFUNDED = "refunded"
    UNKNOWN = "unknown"


class PaymentProvider(str, Enum):
    WHISH = "whish"
    PROMO_CODE = "promo_code"


class PaymentFilterStatus(str, Enum):
    ALL = "all"
    PENDING = "pending"
    SUCCESS = "success"
    FAILED = "failed"
    REFUNDED = "refunded"


class PaymentSortBy(str, Enum):
    NEWEST = "newest"
    OLDEST = "oldest"
    AMOUNT_HIGH = "amount_high"
    AMOUNT_LOW = "amount_low"


class AdminEmailBadgeType(str, Enum):
    ANNOUNCEMENT = "announcement"
    REWARD = "reward"
    SECURITY = "security"
    INFO = "info"


class SessionPedagogyMode(str, Enum):
    """High-level operational mode of the AI Personal Tutor engine."""
    DOCUMENT_GUIDED = "document_guided"       # Driven by attached study materials / related context
    SYLLABUS_DIRECTED = "syllabus_directed"   # Autonomous progression through curriculum / lesson plan (no docs)
    OPEN_CONSULTATION = "open_consultation"   # Free-form live student Q&A, exam prep, or ad-hoc topic deep dive
    ADAPTIVE_PRACTICE = "adaptive_practice"   # Interactive step-by-step problem generation and mastery checks


class BoardItemContentType(str, Enum):
    """Supported blackboard visual card content types."""
    TEXT = "text"
    IMAGE = "image"
    JSON_QUIZ = "json_quiz"
    JSON_TABLE = "json_table"
    JSON_CHART = "json_chart"
    MERMAID_DIAGRAM = "mermaid_diagram"


class RelatedContextKind(str, Enum):
    """Taxonomy of study context and uploaded assets (enables discipline-agnostic classification)."""
    EXERCISE_SHEET = "exercise_sheet"       # Problem sets, worksheets, practice exams, case studies
    REFERENCE_TEXT = "reference_text"       # Textbooks, chapters, monographs, articles, academic reference
    STUDY_NOTES = "study_notes"             # Lecture notes, outlines, revision summaries, slides
    UNRELATED_ASSET = "unrelated_asset"     # Non-academic media (memes, pets, receipts, selfies, off-topic photos)
    UNREADABLE_ASSET = "unreadable_asset"   # Corrupted, illegible, blank, or unresolvable assets
    NO_CONTEXT = "no_context"               # Zero attached documents / purely conceptual or syllabus session

    # Backwards-compatible aliases
    WORKSHEET = "worksheet"
    TEXTBOOK = "textbook"
    NOTES = "notes"
    NOT_HOMEWORK = "not_homework"
    UNREADABLE = "unreadable"
    NONE = "no_context"


class TutorInteractionStrategy(str, Enum):
    """Dynamic pedagogical interaction strategy synthesized by the intelligence engine."""
    # Context-driven strategies (with attached materials)
    SELECT_TASK = "select_task"             # Multiple actionable tasks detected -> invite student to choose target
    RESOLVE_TASK = "resolve_task"           # Single task detected -> immediately demonstrate resolution step-by-step
    EXPLORE_MATERIAL = "explore_material"   # Conceptual or expository material -> explore student focus topic
    UNRELATED_ASSET = "unrelated_asset"     # Disconnected asset -> transparently clarify absence of academic tasks
    UNREADABLE_ASSET = "unreadable_asset"   # Extraction failure -> explain illegibility and request clarification
    INDEXING_PENDING = "indexing_pending"   # Asynchronous processing -> engage student on immediate needs

    # Zero-document strategies (free-form & syllabus-directed)
    DELIVER_LESSON = "deliver_lesson"       # No docs attached -> autonomously introduce syllabus milestone on board
    RESOLVE_CONCEPT = "resolve_concept"     # No docs attached -> visually unpack and illustrate concept from first principles
    RESOLVE_PROBLEM = "resolve_problem"     # No docs attached -> solve student's ad-hoc prompt/problem step-by-step
    OPEN_CONSULTATION = "open_consultation" # No attached assets -> open-ended personal tutoring consultation

    # Backwards-compatible aliases
    PICK_PROBLEM = "pick_problem"
    SOLVE_SINGLE = "solve_single"
    NOT_HOMEWORK = "not_homework"
    UNREADABLE_MATERIAL = "unreadable"
    OPEN_QUESTION = "open_question"


# Direct type aliases so existing imports and tests retain full compatibility
StudyMaterialKind = RelatedContextKind
DocumentKind = RelatedContextKind
TutorOpeningMode = TutorInteractionStrategy


class VerificationStatus(str, Enum):
    """Result status of formal mathematical and logical verification."""
    VERIFIED = "verified"           # Mathematically / symbolically proven correct
    REFUTED = "refuted"             # Proved incorrect (root mismatch, contradiction, or counter-example)
    INDETERMINATE = "indeterminate" # Verification engine cannot formally determine truth
    SYNTAX_ERROR = "syntax_error"   # Invalid mathematical syntax or unparseable expression


class VerificationMethod(str, Enum):
    """Method utilized for deterministic formal verification."""
    SYMBOLIC_EQUIVALENCE = "symbolic_equivalence"   # simplify(a - b) == 0
    EQUATION_ROOT_CHECK = "equation_root_check"     # LHS.subs(var, val) == RHS.subs(var, val)
    NUMERICAL_EVALUATION = "numerical_evaluation"   # abs(val_a - val_b) < tolerance
    DERIVATIVE_CHECK = "derivative_check"           # diff(f, x) == proposed_derivative
    INTEGRAL_CHECK = "integral_check"               # diff(proposed_antiderivative, x) == integrand
    LOGICAL_DEDUCTION = "logical_deduction"         # Direct boolean / identity evaluation


class ProblemType(str, Enum):
    """Taxonomy of problem domains for the verification and reasoning engine."""
    ALGEBRAIC_EQUATION = "algebraic_equation"
    CALCULUS_DERIVATIVE = "calculus_derivative"
    CALCULUS_INTEGRAL = "calculus_integral"
    NUMERICAL_ARITHMETIC = "numerical_arithmetic"
    SIMPLIFICATION = "simplification"
    WORD_PROBLEM = "word_problem"
    GENERAL = "general"


class MasteryLevel(str, Enum):
    """Bayesian Knowledge Tracing mastery categorization."""
    NOVICE = "novice"                 # p_mastery < 0.40
    INTERMEDIATE = "intermediate"     # 0.40 <= p_mastery < 0.80
    MASTERED = "mastered"             # p_mastery >= 0.80


class ConceptReviewStatus(str, Enum):
    """Spaced repetition review schedule status."""
    DUE = "due"                       # Overdue or scheduled for immediate review
    LEARNING = "learning"             # Active learning phase
    REVIEWED = "reviewed"             # Recently reviewed and within retention window


class SafetyViolationCategory(str, Enum):
    """Taxonomy of guardrail and safety filter classifications."""
    SAFE = "safe"
    PROMPT_INJECTION = "prompt_injection"
    INDIRECT_INJECTION = "indirect_injection"
    PII_EXPOSURE = "pii_exposure"
    HARMFUL_CONTENT = "harmful_content"
    MINOR_SAFETY_VIOLATION = "minor_safety_violation"
    PARENTAL_CONSENT_REQUIRED = "parental_consent_required"
    NEURAL_MODERATION_FLAGGED = "neural_moderation_flagged"
