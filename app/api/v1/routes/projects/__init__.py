from fastapi import APIRouter
from .core import router as core_router
from .sessions import router as sessions_router
from .documents import router as documents_router
from .reports import router as reports_router
from .quizzes import router as quizzes_router

router = APIRouter()

router.include_router(core_router)
router.include_router(sessions_router)
router.include_router(documents_router)
router.include_router(reports_router)
router.include_router(quizzes_router)
