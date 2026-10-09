from fastapi import APIRouter
from app.api.v1.routes.admin import auth, kpis, users, organizations, sessions, notifications, pricing, user_rates, payments, emails, promo_codes

router = APIRouter()
router.include_router(auth.router, prefix="/auth", tags=["admin-auth"])
router.include_router(kpis.router, prefix="/kpis", tags=["admin-kpis"])
router.include_router(users.router, prefix="/users", tags=["admin-users"])
# Organization features are disabled until their backend authorization is reviewed.
# router.include_router(organizations.router, prefix="/organizations", tags=["admin-organizations"])
router.include_router(sessions.router, prefix="/sessions", tags=["admin-sessions"])
router.include_router(notifications.router, prefix="/notifications", tags=["admin-notifications"])
router.include_router(pricing.router, prefix="/pricing", tags=["admin-pricing"])
router.include_router(user_rates.router, prefix="/user-rates", tags=["admin-user-rates"])
router.include_router(payments.router, prefix="/payments", tags=["admin-payments"])
router.include_router(emails.router, prefix="/emails", tags=["admin-emails"])
router.include_router(promo_codes.router, prefix="/promo-codes", tags=["admin-promo-codes"])




