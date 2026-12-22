from pydantic import BaseModel, Field, field_validator

MAX_CODE_LENGTH = 20_000

CATEGORIES = {
    "bug",
    "security",
    "performance",
    "formatting",
    "architecture",
    "maintainability",
}

SEVERITIES = {"critical", "high", "medium", "low", "info"}


class ReviewRequest(BaseModel):
    code: str = Field(min_length=1, max_length=MAX_CODE_LENGTH)
    language: str = "python"

    @field_validator("code")
    @classmethod
    def code_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Code must not be blank.")
        return value

    @field_validator("language")
    @classmethod
    def normalize_language(cls, value: str) -> str:
        return value.strip().lower()


class Finding(BaseModel):
    category: str
    severity: str
    line: int | None = None
    issue: str
    explanation: str
    suggestion: str
    historical_rule: str | None = None

    @field_validator("category", mode="before")
    @classmethod
    def normalize_category(cls, value: object) -> str:
        normalized = str(value or "").strip().lower()
        # LLM output is not trusted to stay inside the known set. Unknown
        # categories are bucketed instead of crashing the whole review.
        return normalized if normalized in CATEGORIES else "maintainability"

    @field_validator("severity", mode="before")
    @classmethod
    def normalize_severity(cls, value: object) -> str:
        normalized = str(value or "").strip().lower()
        # Unknown severities count as info so they still cost score points
        # instead of silently scoring as a perfect review.
        return normalized if normalized in SEVERITIES else "info"

    @field_validator("line", mode="before")
    @classmethod
    def normalize_line(cls, value: object) -> int | None:
        try:
            line = int(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return None
        return line if line >= 1 else None


class ReviewResponse(BaseModel):
    quality_rating: float
    summary: str
    findings: list[Finding]
    best_practices: list[str]
    optimizations: list[str]
    # Which engine produced this review: "rule-based" (always available, no
    # API key needed) or "groq" (LLM enrichment when a key is configured).
    engine: str = "rule-based"


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=50)

    @field_validator("username")
    @classmethod
    def normalize_username(cls, value: str) -> str:
        normalized = value.strip()
        if len(normalized) < 3:
            raise ValueError("Username must be at least 3 characters.")
        return normalized


class UserResponse(BaseModel):
    username: str
    api_key: str


class ProgressResponse(BaseModel):
    total_reviews: int
    average_quality: float | None
    best_quality: float | None
    latest_quality: float | None
    improvement: float | None
