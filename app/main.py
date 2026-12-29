"""FastAPI application entrypoint, /docs, exception handlers, and lifespan."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router
from app.api.eval_hooks import router as eval_hooks_router
from app.api.orders import router as orders_router
from app.api.payments import router as payments_router
from app.api.restaurants import router as restaurants_router
from app.api.riders import router as riders_router
from app.api.support import router as support_router
from app.api.tracking import router as tracking_router
from app.core.database import close_db, close_redis, init_db
from app.core.errors import register_exception_handlers
from app.core.rate_limit import RateLimitMiddleware


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Manage startup and graceful shutdown of DB and Redis connections."""
    await init_db()
    yield
    await close_redis()
    await close_db()


def create_app() -> FastAPI:
    """Construct and configure the Tomato Live FastAPI application."""
    application = FastAPI(
        title="Tomato Live API",
        description="Real-time order dispatch, tracking, payments, and AI support backend.",
        version="0.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    register_exception_handlers(application)
    application.add_middleware(RateLimitMiddleware)

    raw_origins = os.environ.get("CORS_ORIGINS", "").strip()
    allowed_origins = (
        [origin.strip() for origin in raw_origins.split(",") if origin.strip()]
        if raw_origins
        else ["*"]
    )
    allow_credentials = "*" not in allowed_origins
    application.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=allow_credentials,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["*"],
    )
    application.include_router(auth_router, prefix="/api", tags=["Auth"])
    application.include_router(restaurants_router, prefix="/api", tags=["Restaurants"])
    application.include_router(eval_hooks_router, prefix="/api", tags=["Evaluation"])
    application.include_router(orders_router, prefix="/api", tags=["Orders"])
    application.include_router(payments_router, prefix="/api", tags=["Payments"])
    application.include_router(riders_router, prefix="/api", tags=["Riders"])
    application.include_router(tracking_router, prefix="/api", tags=["Tracking"])
    application.include_router(support_router, prefix="/api", tags=["Support"])

    @application.get("/", include_in_schema=False)
    async def root() -> dict[str, str]:
        return {
            "service": "Tomato Live API",
            "status": "ok",
            "docs": "/docs",
            "health": "/health",
        }

    @application.get("/health", tags=["Health"])
    async def health_check() -> dict[str, str]:
        return {"status": "ok"}

    return application


app = create_app()
