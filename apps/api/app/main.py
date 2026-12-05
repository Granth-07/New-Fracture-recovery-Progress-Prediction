from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import api_v1_router
from app.core.config import DEV_LOCALHOST_ORIGIN_REGEX, Settings, get_settings
from app.core.db import build_engine, build_session_factory
from app.core.security import LoginThrottle
from app.services.job_reconciler import JobReconciler
from app.services.movement_jobs import MovementJobQueue
from app.services.xray_jobs import XrayJobQueue


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()
    engine = build_engine(resolved_settings.database_url)
    session_factory = build_session_factory(engine)
    xray_job_queue = XrayJobQueue(max_workers=1)
    movement_job_queue = MovementJobQueue(max_workers=1)
    job_reconciler = JobReconciler(
        session_factory, resolved_settings, xray_job_queue, movement_job_queue
    )

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI):
        fastapi_app.state.xray_job_queue.ensure_active()
        fastapi_app.state.movement_job_queue.ensure_active()
        fastapi_app.state.job_reconciler.start()
        try:
            yield
        finally:
            fastapi_app.state.job_reconciler.stop()
            fastapi_app.state.xray_job_queue.shutdown()
            fastapi_app.state.movement_job_queue.shutdown()
            fastapi_app.state.db_engine.dispose()

    app = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    app.state.db_engine = engine
    app.state.db_session_factory = session_factory
    app.state.xray_job_queue = xray_job_queue
    app.state.movement_job_queue = movement_job_queue
    app.state.job_reconciler = job_reconciler
    app.state.login_throttle = LoginThrottle(
        max_attempts=resolved_settings.login_max_attempts,
        window_seconds=resolved_settings.login_window_seconds,
    )

    if resolved_settings.app_env == "development":
        app.add_middleware(
            CORSMiddleware,
            allow_origin_regex=DEV_LOCALHOST_ORIGIN_REGEX,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["*"],
        )
    else:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=resolved_settings.production_cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Content-Type", "X-CSRF-Token"],
        )

    app.include_router(api_v1_router, prefix=resolved_settings.api_v1_prefix)
    return app


app = create_app()
