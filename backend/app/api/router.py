"""API 路由聚合。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import (
    admin,
    auth,
    documents,
    health,
    rules,
    runs,
    tasks,
    templates,
    usage,
    users,
    workflows,
)
from app.core.config import settings

api_router = APIRouter(prefix=settings.api_prefix)
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(documents.router)
api_router.include_router(runs.router)
api_router.include_router(tasks.router)
api_router.include_router(templates.router)
api_router.include_router(rules.router)
api_router.include_router(workflows.router)
api_router.include_router(workflows.schedule_router)
api_router.include_router(usage.router)
api_router.include_router(admin.router)
