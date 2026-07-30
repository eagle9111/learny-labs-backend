from typing import Callable, cast
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from app.api.v1.routes import auth, sessions, documents, classroom, projects
from app.db.connection import Base, engine
from app.models import user, user_connector, token_blocklist, project, session, project_document, session_memory  # Import models so Base knows about them before create_all
from app.core.exceptions import setup_exception_handlers
from app.core.config import get_settings
from app.core.rate_limiter import limiter

settings = get_settings()

# Create tables if they don't exist
Base.metadata.create_all(bind=engine)

# Seed curriculum options if table is empty on startup
from app.db.connection import SessionLocal
from app.services.core.country_service import seed_curriculum_options

db = SessionLocal()
try:
    seed_curriculum_options(db)
finally:
    db.close()

from fastapi.responses import JSONResponse

app = FastAPI(title="Learny Labs API", description="Backend for Smart Blackboard Tutor")
app.state.limiter = limiter

@app.exception_handler(RateLimitExceeded)
def rate_limit_handler(request: Request, exc: RateLimitExceeded):
    return JSONResponse(
        status_code=429,
        content={"detail": f"Rate limit exceeded: {exc.detail}"}
    )

# 1. Global CORS Middleware (Essential for connecting to the React Frontend)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,  # Critical for HttpOnly cookies to be sent back and forth
    allow_methods=["*"],
    allow_headers=["*"],
)

# 2. Global Exception Handlers
setup_exception_handlers(app)

app.include_router(auth.router, prefix="/api/v1/auth", tags=["auth"])
app.include_router(projects.router, prefix="/api/v1/projects", tags=["projects"])
app.include_router(sessions.router, prefix="/api/v1/sessions", tags=["sessions"])
app.include_router(documents.router, prefix="/api/v1/documents", tags=["documents"])
app.include_router(classroom.router, prefix="/api/v1/classroom", tags=["classroom"])

@app.get("/health")
def health_check():
    return {"status": "ok"}
