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

