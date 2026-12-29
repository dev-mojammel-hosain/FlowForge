"""Application factory.

`create_app` is pure: it validates settings, wires the request context, the
typed error handlers, the database pool lifespan, the token verifier and the
routers. The module-level `app` exists only so `uvicorn app.main:app` has a
target; tests always build their own instance with explicit settings.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI

from . import SERVICE_VERSION
from .auth import TokenVerifier
from .config import Settings
from .db import Database
from .errors import register_error_handlers
from .logging_conf import configure_logging
from .middleware import RequestContextMiddleware
from .platform_compat import ensure_windows_selector_loop
from .routers import (
    analyses as analyses_router,
    catalog as catalog_router,
    diagnostics,
    flows as flows_router,
    health,
    imports as imports_router,
    media as media_router,
    review as review_router,
    scenarios as scenarios_router,
    session,
    simulations as simulations_router,
    sources as sources_router,
    timeline as timeline_router,
    workspaces,
)

ensure_windows_selector_loop()


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved = settings or Settings()
    configure_logging()
    database = Database(resolved)
    tokens = TokenVerifier(resolved)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        await database.open()
        try:
            yield
        finally:
            await database.close()

    application = FastAPI(
        title="FlowForge API",
        version=SERVICE_VERSION,
        description=(
            "Business rules and authorization for FlowForge. Verified Supabase sessions, "
            "account context and workspace commands live under /api/v1."
        ),
        lifespan=lifespan,
        openapi_url="/internal/openapi.json",
        docs_url=None,
        redoc_url=None,
    )
    application.state.settings = resolved
    application.state.db = database
    application.state.tokens = tokens
    # A deployment that offers Verified reauthentication sets this to an object
    # with `async verify(identity, proof) -> bool`; the default refuses step-up.
    application.state.reauth = None

    application.add_middleware(RequestContextMiddleware, settings=resolved)
    register_error_handlers(application)
    application.include_router(health.router)
    if resolved.diagnostics_enabled:
        application.include_router(diagnostics.router)
    application.include_router(session.router)
    application.include_router(workspaces.router)
    application.include_router(flows_router.router)
    application.include_router(imports_router.router)
    application.include_router(media_router.router)
    application.include_router(sources_router.router)
    application.include_router(analyses_router.router)
    application.include_router(timeline_router.router)
    application.include_router(catalog_router.router)
    application.include_router(review_router.router)
    application.include_router(scenarios_router.router)
    application.include_router(simulations_router.router)
    return application


app = create_app()
