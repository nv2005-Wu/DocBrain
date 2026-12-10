"""FastAPI 应用入口。"""

from __future__ import annotations

import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.router import api_router
from app.core.config import settings
from app.core.errors import AppError
from app.core.infra.storage import storage
from app.core.logging import get_logger, setup_logging
from app.core.security.ratelimit import RateLimitMiddleware
from app.db.session import dispose_engine, init_db

setup_logging()
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("starting %s v%s env=%s", settings.app_name, settings.app_version, settings.env)
    try:
        await init_db()
        storage.ensure_bucket()
    except Exception as exc:  # noqa: BLE001 - 启动期依赖不可用不应直接崩
        logger.warning("startup check failed: %s", exc)
    yield
    await dispose_engine()
    logger.info("shutdown complete")


app = FastAPI(
    title="DocBrain API",
    description="企业级智能文档处理 Agent 平台 —— REST API（OpenAPI 3.0）",
    version=settings.app_version,
    lifespan=lifespan,
    docs_url="/docs" if settings.docs_enabled else None,
    redoc_url="/redoc" if settings.docs_enabled else None,
    openapi_url="/openapi.json" if settings.docs_enabled else None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=settings.cors_allow_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-RateLimit-Limit", "X-RateLimit-Remaining"],
)
app.add_middleware(RateLimitMiddleware)


@app.middleware("http")
async def access_log(request: Request, call_next):
    started = time.perf_counter()
    response = await call_next(request)
    cost = (time.perf_counter() - started) * 1000
    if not request.url.path.startswith(("/health", "/api/v1/health")):
        logger.info(
            "request %s %s -> %s (%.1fms)",
            request.method,
            request.url.path,
            response.status_code,
            cost,
            extra={"method": request.method, "path": request.url.path, "status": response.status_code, "ms": round(cost, 1)},
        )
    return response


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"code": exc.code, "message": exc.message, "detail": exc.detail},
    )


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    details = []
    for error in exc.errors():
        item = {k: v for k, v in error.items() if k != "ctx"}
        if error.get("ctx"):
            item["ctx"] = {k: str(v) for k, v in error["ctx"].items()}
        if error.get("input") is not None and not isinstance(error["input"], (str, int, float, bool, list, dict)):
            item["input"] = str(error["input"])
        details.append(item)
    return JSONResponse(
        status_code=422,
        content={"code": "VALIDATION_ERROR", "message": "参数校验失败", "detail": details},
    )


@app.exception_handler(Exception)
async def unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled error on %s", request.url.path)
    return JSONResponse(
        status_code=500,
        content={"code": "INTERNAL_ERROR", "message": "服务器内部错误，请稍后重试"},
    )


app.include_router(api_router)


@app.get("/health", include_in_schema=False)
async def root_health() -> dict[str, str]:
    return {"status": "ok", "version": settings.app_version}


@app.get("/", include_in_schema=False)
async def root() -> dict[str, str]:
    return {
        "app": settings.app_name,
        "version": settings.app_version,
        "docs": "/docs",
        "api": settings.api_prefix,
    }
