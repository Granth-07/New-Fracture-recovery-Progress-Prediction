from fastapi import APIRouter

from app.api.v1.admin import router as admin_router
from app.api.v1.analyses import router as analyses_router
from app.api.v1.auth import router as auth_router
from app.api.v1.cases import router as cases_router
from app.api.v1.health import router as health_router
from app.api.v1.models import router as models_router
from app.api.v1.plans import router as plans_router
from app.api.v1.prescriptions import router as prescriptions_router
from app.api.v1.sessions import router as sessions_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router, tags=["health"])
api_v1_router.include_router(auth_router)
api_v1_router.include_router(admin_router)
api_v1_router.include_router(cases_router)
api_v1_router.include_router(analyses_router)
api_v1_router.include_router(models_router)
api_v1_router.include_router(plans_router)
api_v1_router.include_router(prescriptions_router)
api_v1_router.include_router(sessions_router)
