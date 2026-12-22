import logging
import secrets
import sqlite3
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.auth import get_current_user
from app.config import GROQ_API_KEY
from app.schemas import (
    ProgressResponse,
    ReviewRequest,
    ReviewResponse,
    UserCreate,
    UserResponse,
)
from app.services.database import (
    create_user,
    get_review_progress,
    get_reviews,
    init_db,
    save_review,
)
from app.services.historical_rules import load_rules
from app.services.language_config import get_language_config
from app.services.reviewer import CodeReviewer
from app.services.rule_based import review_code_rule_based

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"

app = FastAPI(
    title="24/7 Intelligent Code Reviewer",
    description=(
        "Rule-based code review for Python, JavaScript, and SQL, with "
        "optional Groq LLM enrichment when GROQ_API_KEY is configured."
    ),
    version="0.2.0",
)

init_db()


@app.get("/")
def root():
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/health")
def health():
    return {
        "status": "ok",
        "engine": "groq" if GROQ_API_KEY else "rule-based",
        "groq_configured": bool(GROQ_API_KEY),
    }


@app.post("/users", response_model=UserResponse)
def register_user(request: UserCreate):
    api_key = secrets.token_urlsafe(32)

    try:
        create_user(
            username=request.username,
            api_key=api_key,
        )
    except sqlite3.IntegrityError:
        raise HTTPException(
            status_code=409,
            detail="Username already exists. Choose another username.",
        )

    # The plain-text key is returned exactly once. Only its hash is stored.
    return {
        "username": request.username,
        "api_key": api_key,
    }


@app.post("/review", response_model=ReviewResponse)
def review_code(
    request: ReviewRequest,
    current_user: dict = Depends(get_current_user),
):
    try:
        get_language_config(request.language)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        )

    rules = load_rules()

    result = None
    if GROQ_API_KEY:
        try:
            result = CodeReviewer(GROQ_API_KEY).review(
                code=request.code,
                language=request.language,
                historical_rules=rules,
            )
        except Exception:
            # Groq being down or returning unusable output must not take
            # the review down with it. Fall back to the rule-based engine
            # and say so in the result.
            logger.exception("Groq review failed, using rule-based engine")

    if result is None:
        result = review_code_rule_based(
            code=request.code,
            language=request.language,
            historical_rules=rules,
        )
        if GROQ_API_KEY:
            result.summary = (
                "Groq enrichment was unavailable, so this is a "
                "rule-based review. " + result.summary
            )

    save_review(
        user_id=current_user["id"],
        language=request.language,
        code=request.code,
        quality_rating=result.quality_rating,
        summary=result.summary,
    )

    return result


@app.get("/reviews")
def review_history(
    current_user: dict = Depends(get_current_user),
):
    return {
        "reviews": get_reviews(
            user_id=current_user["id"],
        ),
    }


@app.get("/progress", response_model=ProgressResponse)
def review_progress(
    current_user: dict = Depends(get_current_user),
):
    return get_review_progress(
        user_id=current_user["id"],
    )


app.mount(
    "/",
    StaticFiles(
        directory=FRONTEND_DIR,
        html=True,
    ),
    name="frontend",
)
