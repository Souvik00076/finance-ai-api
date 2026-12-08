from fastapi import APIRouter

from app.api.v1.auth.router import router as auth_router
from app.api.v1.settings.router import router as settings_router
from app.api.v1.analytics.router import router as analytics_router
from app.api.v1.analytics.income_router import router as income_analytics_router
from app.api.v1.analytics.explore_router import router as explore_analytics_router
from app.api.v1.projects.router import router as projects_router

api_router = APIRouter()

# Include endpoint routers
api_router.include_router(auth_router)  # /api/v1/auth/*
api_router.include_router(settings_router)
api_router.include_router(analytics_router)  # /api/v1/analytics/*
api_router.include_router(income_analytics_router)  # /api/v1/analytics/income/*
api_router.include_router(explore_analytics_router)  # /api/v1/analytics/{periods,trend,breakdown,...}
api_router.include_router(projects_router)  # /api/v1/projects/*, /api/v1/expenses/{id}/project
