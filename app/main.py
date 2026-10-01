import os
import asyncio
from typing import Callable, cast
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from app.api.v1.routes import auth, sessions, documents, classroom, projects
from app.models import user, user_connector, token_blocklist, project, session, project_document, session_memory, session_image, active_board_item, session_board_note, session_transcript, session_lesson_plan, session_report, user_learning_profile, quiz
from app.core.exceptions import setup_exception_handlers
from app.core.config import get_settings
from app.core.rate_limiter import limiter

from asgi_correlation_id import CorrelationIdMiddleware
import logging.config


# Scale thread pool proportionally to available CPUs.
# On 6-CPU VPS with 4 workers: 6*8 = 48 threads per worker (safe, avoids 800-thread RAM spike).
os.environ["ANYIO_MAX_THREADS"] = str(max(40, (os.cpu_count() or 4) * 8))

class CleanLogFormatter(logging.Formatter):
    """
    Minimalist, human-readable terminal log formatter.
    Strips verbose package paths and prints clean timestamps and messages.
    """
    def format(self, record: logging.LogRecord) -> str:
        time_str = self.formatTime(record, "%H:%M:%S")
        level = record.levelname[0]
        # Extract a short clean module name (e.g. classroom_agent_service -> Classroom)
        raw_name = record.name.split('.')[-1]
        clean_name = raw_name.replace('_service', '').replace('_tool', '').title()
        
        # Color or format prefix
        prefix = f"{time_str} [{level}] {clean_name}:" if clean_name != "App" else f"{time_str} [{level}]:"
        return f"{prefix} {record.getMessage()}"

LOGGING_CONFIG = {
    'version': 1,
    'disable_existing_loggers': False,
    'filters': {
        'correlation_id': {
            '()': 'asgi_correlation_id.CorrelationIdFilter',
            'uuid_length': 32,
            'default_value': '-'
        },
    },
    'formatters': {
        'clean': {
            '()': CleanLogFormatter,
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'clean',
            'filters': ['correlation_id'],
        },
    },
    'root': {
        'handlers': ['console'],
        'level': 'INFO',
    },
    'loggers': {
        'app': {
            'handlers': ['console'],
            'level': 'INFO',
            'propagate': False,
        },
        'uvicorn': {
            'handlers': ['console'],
            'level': 'INFO',
            'propagate': False,
        },
        'uvicorn.error': {
            'handlers': ['console'],
            'level': 'INFO',
            'propagate': False,
        },
        'uvicorn.access': {
            'handlers': [],
            'level': 'ERROR',
            'propagate': False,
        },
        'httpx': {
            'handlers': [],
            'level': 'WARNING',
            'propagate': False,
        },
        'httpcore': {
            'handlers': [],
            'level': 'WARNING',
            'propagate': False,
        },
        'watchfiles': {
            'handlers': [],
            'level': 'WARNING',
            'propagate': False,
        },
        'google': {
            'handlers': [],
            'level': 'WARNING',
            'propagate': False,
        },
    }
}
logging.config.dictConfig(LOGGING_CONFIG)

settings = get_settings()

from contextlib import asynccontextmanager
from app.db.connection import SessionLocal, engine, Base
from app.shared.services.country_service import seed_curriculum_options
from app.shared.services.pricing_service import seed_default_pricing_plans_if_empty
from app.shared.services.admin_auth_service import seed_default_admin_if_empty

from app.shared.services.cache_service import cache_service
from app.shared.services.maintenance_service import run_periodic_maintenance

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Ensure all tables exist
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Defensive schema check: ensure recently added columns in 'sessions' exist on production PostgreSQL
        import sqlalchemy as sa
        await conn.execute(sa.text("""
            DO $$ 
            BEGIN 
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name='sessions' AND column_name='is_flagged'
                ) THEN 
                    ALTER TABLE sessions ADD COLUMN is_flagged BOOLEAN NOT NULL DEFAULT FALSE;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name='sessions' AND column_name='flag_reason'
                ) THEN 
                    ALTER TABLE sessions ADD COLUMN flag_reason VARCHAR NULL;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name='sessions' AND column_name='flagged_at'
                ) THEN 
                    ALTER TABLE sessions ADD COLUMN flagged_at TIMESTAMP NULL;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name='sessions' AND column_name='token_allowance_addon'
                ) THEN 
                    ALTER TABLE sessions ADD COLUMN token_allowance_addon INTEGER NOT NULL DEFAULT 0;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name='sessions' AND column_name='unbanned_token_floor'
                ) THEN 
                    ALTER TABLE sessions ADD COLUMN unbanned_token_floor INTEGER NOT NULL DEFAULT 0;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name='sessions' AND column_name='unbanned_at'
                ) THEN 
                    ALTER TABLE sessions ADD COLUMN unbanned_at TIMESTAMP NULL;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name='users' AND column_name='credits'
                ) THEN 
                    ALTER TABLE users ADD COLUMN credits INTEGER NOT NULL DEFAULT 0;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name='payment_transactions' AND column_name='user_email'
                ) THEN 
                    ALTER TABLE payment_transactions ADD COLUMN user_email VARCHAR NULL;
                    ALTER TABLE payment_transactions ADD COLUMN plan_name VARCHAR NULL;
                    ALTER TABLE payment_transactions ADD COLUMN ip_address VARCHAR NULL;
                    ALTER TABLE payment_transactions ADD COLUMN user_agent VARCHAR NULL;
                    ALTER TABLE payment_transactions ADD COLUMN callback_count INTEGER NOT NULL DEFAULT 0;
                    ALTER TABLE payment_transactions ADD COLUMN error_code VARCHAR NULL;
                    ALTER TABLE payment_transactions ADD COLUMN error_message VARCHAR NULL;
                    ALTER TABLE payment_transactions ADD COLUMN audit_trail JSON NULL;
                    ALTER TABLE payment_transactions ADD COLUMN settled_at TIMESTAMP WITH TIME ZONE NULL;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name='payment_transactions' AND column_name='idempotency_key'
                ) THEN 
                    ALTER TABLE payment_transactions ADD COLUMN idempotency_key VARCHAR NULL;
                    CREATE INDEX IF NOT EXISTS ix_payment_transactions_idempotency_key ON payment_transactions (idempotency_key);
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name='credit_transfers' AND column_name='idempotency_key'
                ) THEN 
                    ALTER TABLE credit_transfers ADD COLUMN idempotency_key VARCHAR NULL;
                    CREATE INDEX IF NOT EXISTS ix_credit_transfers_idempotency_key ON credit_transfers (idempotency_key);
                END IF;
            END $$;
        """))


    # Seed curriculum options, pricing plans, super admin, and run initial storage/DB maintenance
    async with SessionLocal() as db:
        await seed_curriculum_options(db)
        await seed_default_pricing_plans_if_empty(db)
        await seed_default_admin_if_empty(db)
        await run_periodic_maintenance(db)

    # Launch daily background maintenance task (runs every 24 hours)
    async def _maintenance_worker():
        while True:
            try:
                await asyncio.sleep(86400)
                async with SessionLocal() as db:
                    await run_periodic_maintenance(db)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logging.getLogger("learny.maintenance").warning(f"[Maintenance] Background loop error: {e}")

    maintenance_task = asyncio.create_task(_maintenance_worker())

    yield

    # Cleanly cancel background maintenance worker on shutdown
    maintenance_task.cancel()
    try:
        await maintenance_task
    except asyncio.CancelledError:
        pass

    # Cleanly close Redis connection pool on shutdown
    await cache_service.close()

from fastapi.responses import JSONResponse

app = FastAPI(title="Learny Labs API", description="Backend for Smart Blackboard Tutor", lifespan=lifespan)
app.state.limiter = limiter

@app.exception_handler(RateLimitExceeded)
def rate_limit_handler(request: Request, exc: RateLimitExceeded):
    return JSONResponse(
        status_code=429,
        content={"detail": f"Rate limit exceeded: {exc.detail}"}
    )

# 1. Distributed Tracing (Correlation ID) Middleware
app.add_middleware(CorrelationIdMiddleware)

# 2. Defensive HTTP Security Headers Middleware (HSTS, nosniff, DENY framing)
from app.core.security_headers_middleware import SecurityHeadersMiddleware
app.add_middleware(SecurityHeadersMiddleware)

# 3. Request Body Limit Middleware (prevents DoS via oversized JSON payloads)
from app.core.body_limit_middleware import RequestBodyLimitMiddleware
app.add_middleware(RequestBodyLimitMiddleware)

# 4. CSRF Protection Middleware (custom header check for state-changing requests)
from app.core.csrf_middleware import CSRFHeaderMiddleware
app.add_middleware(CSRFHeaderMiddleware)

# 5. GZip Compression Middleware (Compresses API responses >= 1000 bytes to cut transfer latency)
from fastapi.middleware.gzip import GZipMiddleware
app.add_middleware(GZipMiddleware, minimum_size=1000)

# 6. Global CORS Middleware (Outer wrapper for React Frontend connection - MUST BE ADDED LAST)
# Supports learny-labs.com, vercel.app (e.g. learnylabs.vercel.app), ngrok tunnels, and local dev
cors_origin_regex = (
    r"^https://([a-zA-Z0-9-]+\.)?(learny-labs\.com|vercel\.app|ngrok-free\.app|ngrok-free\.dev|ngrok\.app|ngrok\.io)$"
    if settings.ENVIRONMENT.lower() == "production"
    else r"^https?://([a-zA-Z0-9-]+\.)?(localhost|127\.0\.0\.1|learny-labs\.com|lvh\.me|vercel\.app|ngrok-free\.app|ngrok-free\.dev|ngrok\.app|ngrok\.io|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)(:\d+)?$"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
    allow_origin_regex=cors_origin_regex,
)

# 4. Global Exception Handlers
setup_exception_handlers(app)

from app.api.v1.routes import auth, sessions, documents, classroom, projects, persona, learning_profile, tts, organization, admin, pricing, support, stt, reviews, payments

app.include_router(auth.router, prefix="/api/v1/auth", tags=["auth"])
app.include_router(support.router, prefix="/api/v1/support", tags=["support"])
app.include_router(admin.router, prefix="/api/v1/admin", tags=["admin"])
app.include_router(pricing.router, prefix="/api/v1/pricing", tags=["pricing"])
app.include_router(payments.router, prefix="/api/v1/payments", tags=["payments"])
app.include_router(organization.router, prefix="/api/v1", tags=["organization"])
app.include_router(projects.router, prefix="/api/v1/projects", tags=["projects"])
app.include_router(sessions.router, prefix="/api/v1/sessions", tags=["sessions"])
app.include_router(documents.router, prefix="/api/v1/documents", tags=["documents"])
app.include_router(classroom.router, prefix="/api/v1/classroom", tags=["classroom"])
app.include_router(persona.router, prefix="/api/v1/persona", tags=["persona"])
app.include_router(learning_profile.router, prefix="/api/v1/learning-profile", tags=["learning-profile"])
app.include_router(tts.router, prefix="/api/v1/tts", tags=["tts"])
app.include_router(stt.router, prefix="/api/v1/stt", tags=["stt"])
app.include_router(reviews.router, prefix="/api/v1/reviews", tags=["reviews"])

@app.api_route("/health", methods=["GET", "HEAD"])
@app.api_route("/api/v1/health", methods=["GET", "HEAD"])
async def health_check():
    return {"status": "ok"}

